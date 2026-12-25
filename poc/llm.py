#!/usr/bin/env python3
"""The house's language models behind one gateway (#42, #137; docs/AI-GATEWAY.md): agentgateway on the host's own machine. A client asks for a
name (plan, talk, see) with a key of its own, which has a budget and is worth nothing outside this game; the provider's key never leaves the gateway.

    llm.py check                                                 llm.yaml is valid
    llm.py provider <id> --url https://.../v1 [--key-file F]     a server that speaks OpenAI's chat API; again: changes it
    llm.py model <name> <provider> <model> --price IN,OUT | --free [--extra '{"json": "for the request"}']
                                                                 which model answers a name; the price is in USD per million tokens
    llm.py forget <provider>                                     the provider, and the names it answered
    llm.py on|off [<provider>]                                   the gateway, or one provider
    llm.py key <client> [--day-usd 0.10] [--names plan,talk]     a client's key, put in its namespace: robot-a, robot-b, or a player
    llm.py unkey <client> | drop-client <client>                 it stops working at once (drop-client: silent when there is none)
    llm.py status [--json]                                       names, providers and what each key spent; never an address or a key
    llm.py try <name>                                            one question through the gateway, with the host's own key
    llm.py down                                                  the gateway and every key away; the providers stay written down

What the host chose is <state>/llm/llm.json, 0600: a provider's key is a path there, and of a client's key only its SHA-256. Standard library only."""
from __future__ import annotations

import argparse
import base64
import contextlib
import fcntl
import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import stat
import subprocess
import sys
import tempfile
import urllib.parse
from decimal import Decimal, InvalidOperation
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import brains  # noqa: E402
import participant  # noqa: E402
from watcher import WATCHER_LABEL, affinity  # noqa: E402

NS, APP, PORT = "ai-gateway", "ai-gateway", 4000
CLIENT = "edge-mesh/llm"               # a client's pod carries it: the only ones the network lets through
NAME = re.compile(r"[a-z][a-z0-9-]{1,19}")
MODEL = re.compile(r"[A-Za-z0-9._:/@-]{1,120}")
BUDGETS = {"hour_tokens": "1h", "day_tokens": "24h", "day_usd": "24h"}
RANGE = {"asks_a_minute": (1, 600), "request_kb": (4, 4096)}
NOT_PUBLIC = ["10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16"]
CUT = ("max_completion_tokens", "n")   # other ways to ask for a longer answer, or for several: taken out of every question
UID = 65532                            # the image's own


class LlmError(Exception):
    pass


def usd(v, what: str) -> Decimal:
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        raise LlmError(f"{what}: an amount in USD, such as 0.25") from None
    if not d.is_finite() or not 0 <= d <= 1000 or d != round(d, 6):
        raise LlmError(f"{what}: from 0 to 1000 USD, six decimals at most")
    return d


def load(path: Path) -> dict:
    cfg = brains.parse(path.read_text(encoding="utf-8"))
    if set(cfg) != {"names", "budgets", "house", "limits"} or not cfg["names"]:
        raise LlmError("llm.yaml has names, budgets, house and limits")
    for n, v in cfg["names"].items():
        if not NAME.fullmatch(n) or not isinstance(v, dict) or set(v) != {"what", "answer"} or not isinstance(v["what"], str):
            raise LlmError(f"names: {n} has what and answer")
        if not isinstance(v["answer"], int) or not 1 <= v["answer"] <= 4000:
            raise LlmError(f"names: {n}: answer is 1 to 4000 tokens")
    b = cfg["budgets"]
    if set(b) != set(BUDGETS) or set(cfg["house"]) != {"day_usd"}:
        raise LlmError(f"budgets has {', '.join(BUDGETS)}; house has day_usd")
    for k in ("hour_tokens", "day_tokens"):
        if not isinstance(b[k], int) or b[k] < 1:
            raise LlmError(f"budgets: {k} is a whole number of tokens")
    b["day_usd"], cfg["house"]["day_usd"] = usd(b["day_usd"], "budgets: day_usd"), usd(cfg["house"]["day_usd"], "house: day_usd")
    if set(cfg["limits"]) != set(RANGE):
        raise LlmError(f"limits has {', '.join(RANGE)}")
    for k, (lo, hi) in RANGE.items():
        if not isinstance(cfg["limits"][k], int) or not lo <= cfg["limits"][k] <= hi:
            raise LlmError(f"limits: {k} goes from {lo} to {hi}")
    return cfg


# --- what the host chose -------------------------------------------------------------------------------------------------
def read(state: Path) -> dict:
    try:
        s = json.loads((state / "llm" / "llm.json").read_text())
    except FileNotFoundError:
        s = {}
    except (OSError, ValueError) as e:
        raise LlmError(f"llm.json: {e}") from None
    return {"on": False, "providers": {}, "models": {}, "keys": {}, "leaving": [], **s}


def private_file(p: Path, text: str) -> None:
    p.parent.mkdir(mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".llm.")   # 0600
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, p)


def write(state: Path, s: dict) -> None:
    private_file(state / "llm" / "llm.json", json.dumps(s, indent=1))


def key_of(p: dict) -> str:
    if not p.get("key_file"):
        return ""
    f = Path(p["key_file"])
    try:
        if stat.S_IMODE(f.stat().st_mode) & 0o077:
            raise LlmError(f"the key file {f}: others can read it (chmod 600)")
        k = f.read_text().strip()
    except OSError as e:
        raise LlmError(f"the key file {f}: {e.strerror}") from None
    if not re.fullmatch(r"[\x21-\x7e]{8,400}", k):
        raise LlmError(f"the key file {f}: one line with the key")
    return k


def provider(s: dict, name: str, url: str, key_file: str | None) -> None:
    if not NAME.fullmatch(name):
        raise LlmError("a provider's name is 2 to 20 of a-z, 0-9 and -")
    u = urllib.parse.urlsplit(url)
    try:
        port = u.port != 0
    except ValueError:
        port = False
    if not port or u.scheme not in ("http", "https") or not u.hostname or u.username or u.query or u.fragment:
        raise LlmError("--url is http(s)://<host>[:port]/<path>, without a user or a key in it")
    p = {"url": url.rstrip("/"), "key_file": str(Path(key_file).expanduser().resolve()) if key_file else None,
         "on": s["providers"].get(name, {}).get("on", True)}   # written down again, one that was off stays off
    if key_of(p) and u.scheme == "http" and not private(u.hostname):
        raise LlmError("a key over plain http to a public address would be read on the way: use https")
    s["providers"][name] = p


def model(s: dict, cfg: dict, name: str, prov: str, upstream: str, price: str | None, free: bool, extra: str | None) -> None:
    if name not in cfg["names"]:
        raise LlmError(f"the names are {', '.join(cfg['names'])} (llm.yaml)")
    if prov not in s["providers"]:
        raise LlmError(f"no provider {prov}: mesh host llm provider {prov} --url ... first")
    if not MODEL.fullmatch(upstream):
        raise LlmError("the model is its name at that provider")
    if bool(price) == free:   # the gateway counts nothing in USD for a model it has no price of, and lets it through: seen, 1.8.1
        raise LlmError("say what it costs: --price IN,OUT in USD per million tokens, or --free for a server of your own")
    a = price.split(",") if price else ["0", "0"]
    if len(a) != 2:
        raise LlmError("--price IN,OUT: two amounts, USD per million tokens")
    cost = [str(usd(x.strip(), "--price")) for x in a]
    for n, m in s["models"].items():
        if n != name and m["model"] == upstream and m["price"] != cost:   # the gateway knows a model by its name: it has one price
            if m["provider"] != prov:
                raise LlmError(f"{upstream} answers {n} at another price, from {m['provider']}: a model has one")
            m["price"] = cost
    try:
        more = json.loads(extra) if extra else {}
    except ValueError:
        more = None
    if not isinstance(more, dict) or set(more) & {"messages", "stream", "stream_options", "model", "max_tokens", *CUT} or not isinstance(more.get("provider", {}), dict):
        raise LlmError("--extra is a JSON object without messages, stream, model or how long an answer is; its provider, if any, is an object too")
    s["models"][name] = {"provider": prov, "model": upstream, "price": cost, "extra": more}


def add_key(s: dict, cfg: dict, client: str, day_usd: str | None, names: str | None) -> str:
    if not NAME.fullmatch(client):
        raise LlmError("a client is robot-a, robot-b, host or a player's name")
    d = usd(day_usd, "--day-usd") if day_usd is not None else cfg["budgets"]["day_usd"]
    if d <= 0:
        raise LlmError("--day-usd: more than 0 (unkey takes the key away)")
    want = [n for n in names.split(",") if n] if names else list(cfg["names"])
    if not want or set(want) - set(cfg["names"]):
        raise LlmError(f"--names: of {', '.join(cfg['names'])}")
    others = sum((Decimal(k["day_usd"]) for c, k in s["keys"].items() if c != client), Decimal(0))
    if others + d > cfg["house"]["day_usd"]:
        raise LlmError(f"the keys would add up to {others + d} USD a day, and the house's limit is {cfg['house']['day_usd']} (llm.yaml, house: day_usd)")
    key = "vk-" + secrets.token_hex(24)
    s["keys"][client] = {"sha256": hashlib.sha256(key.encode()).hexdigest(), "day_usd": str(d), "names": want}
    return key


# --- the gateway ---------------------------------------------------------------------------------------------------------
def answering(s: dict) -> dict:
    return {n: m for n, m in s["models"].items() if s["providers"].get(m["provider"], {}).get("on")}


def gateway_config(cfg: dict, s: dict) -> tuple[dict, dict]:
    """(agentgateway's own file, its prices). Its admin address stays inside the pod."""
    keys = [{"keyHash": f"sha256:{k['sha256']}", "metadata": {"name": c}, "allowedModels": k["names"], "budgets": [
        {"name": b, "limit": {"unit": "USD" if b == "day_usd" else "Tokens", "amount": float(k["day_usd"]) if b == "day_usd" else cfg["budgets"][b]},
         "window": {"rolling": w}, "onBudgetExceeded": "Block"} for b, w in BUDGETS.items()]} for c, k in sorted(s["keys"].items())]
    models, prices = [], {}
    for n, m in sorted(answering(s).items()):
        p = s["providers"][m["provider"]]
        more = dict(m["extra"])
        if urllib.parse.urlsplit(p["url"]).hostname == "openrouter.ai":   # many servers behind one name: none dearer than the price written down
            more["provider"] = {**more.get("provider", {}), "max_price": {"prompt": float(m["price"][0]), "completion": float(m["price"][1])}}
        params = {"model": m["model"], "baseUrl": p["url"], **({"apiKey": {"file": f"/config/{m['provider']}.key"}} if p.get("key_file") else {})}
        models.append({"name": n, "provider": "openAI", "params": params, "overrides": {**more, "max_tokens": cfg["names"][n]["answer"]},
                       "transformation": {k: 'fail("remove")' for k in CUT}})
        prices[m["model"]] = {"rates": {"input": m["price"][0], "output": m["price"][1]}}
    ask = cfg["limits"]["asks_a_minute"]
    return {"config": {"adminAddr": "127.0.0.1:15000", "database": {"url": "sqlite:///data/spent.db"}, "storage": {"mode": "readOnly"},
                       "modelCatalog": [{"file": "/config/prices.json"}]},
            "frontendPolicies": {"http": {"maxBufferSize": cfg["limits"]["request_kb"] * 1024}},
            # one way in: on the others (/v1/completions, /v1/responses) the answer's length was not cut, or the model's name not changed (seen, 1.8.1)
            "llm": {"port": PORT, "policies": {"apiKey": {"mode": "strict", "keys": keys}, "authorization": {"rules": [{"require": 'request.path == "/v1/chat/completions"'}]}, "localRateLimit": [
                {"maxTokens": ask, "tokensPerFill": ask, "fillInterval": "60s", "type": "requests", "key": "apiKey.name"}]}, "models": models}
            }, {"providers": {"openai": {"models": prices}}}


def private(host: str) -> list[str]:
    """The private addresses a host name means here; none: it is on the internet."""
    try:
        got = {i[4][0] for i in socket.getaddrinfo(host, None, socket.AF_INET)}
    except OSError:
        raise LlmError(f"{host}: no such name") from None
    return sorted(a for a in got if any(ipaddress.ip_address(a) in ipaddress.ip_network(n) for n in NOT_PUBLIC))


def way_out(s: dict) -> tuple[list, list]:
    """(the rules out of the gateway's pod, the ports of servers on a private address)."""
    rules, near = [], set()
    for name in sorted({m["provider"] for m in answering(s).values()}):
        u = urllib.parse.urlsplit(s["providers"][name]["url"])
        port, at = u.port or (443 if u.scheme == "https" else 80), private(u.hostname)
        if any(ipaddress.ip_address(a).is_loopback for a in at):
            raise LlmError(f"provider {name}: 127.0.0.1 would be the gateway's own pod: use the machine's address, and let the model's server listen on it")
        to = [{"ipBlock": {"cidr": f"{a}/32"}} for a in at] or [{"ipBlock": {"cidr": "0.0.0.0/0", "except": NOT_PUBLIC}}]
        rules.append({"to": to, "ports": [{"port": port, "protocol": "TCP"}]})
        near |= {port} if at else set()
    return rules, sorted(near)


def packed(files: dict) -> dict:
    """A Secret's `data`: with `stringData` a file taken out of it would stay in the cluster after an apply."""
    return {k: base64.b64encode(v.encode()).decode() for k, v in files.items()}


def home(client: str) -> str:
    return "house" if client in brains.ROBOTS else participant.namespace(client)


def manifests(cfg: dict, s: dict, image: str, meter: str, cni: str) -> dict:
    if not s["on"]:   # off needs nothing of a provider: not its key's file, not its name in the DNS. So it always works, and the key leaves the cluster
        s = {**s, "providers": {}}
    conf, prices = gateway_config(cfg, s)
    files = {"config.yaml": json.dumps(conf), "prices.json": json.dumps(prices)}
    for name in sorted({m["provider"] for m in answering(s).values()}):
        if s["providers"][name].get("key_file"):
            files[f"{name}.key"] = key_of(s["providers"][name])
    out, near = way_out(s)
    md = lambda name: {"name": name, "namespace": NS, "labels": {"app": APP}}   # noqa: E731
    me, quiet = {"matchLabels": {"app": APP}}, {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "capabilities": {"drop": ["ALL"]}}
    dns = {"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}}, "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}}}],
           "ports": [{"protocol": "UDP", "port": 53}, {"protocol": "TCP", "port": 53}]}
    door = sorted({home(c) for c in s["keys"] if c != "host"})
    items = [
        # the watcher's label: poc/watcher-policy.yaml then holds every pod here to an own machine that is not the control plane (golden rule 7)
        {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": NS, "labels": {
            WATCHER_LABEL: "host", "pod-security.kubernetes.io/enforce": "restricted", "pod-security.kubernetes.io/enforce-version": "latest"}}},
        {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy", "metadata": md("clients-in-models-out"), "spec": {
            "podSelector": {}, "policyTypes": ["Ingress", "Egress"], "egress": [dns, *out],
            "ingress": [{"from": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": n}}, "podSelector": {"matchLabels": {CLIENT: "yes"}}}
                                  for n in door], "ports": [{"port": PORT, "protocol": "TCP"}]}] if door else []}},
        {"apiVersion": "v1", "kind": "Secret", "metadata": md("config"), "data": packed(files)},
        {"apiVersion": "v1", "kind": "PersistentVolumeClaim", "metadata": md("spent"), "spec": {   # what each key spent outlives the pod
            "accessModes": ["ReadWriteOnce"], "resources": {"requests": {"storage": "64Mi"}}}},
        {"apiVersion": "v1", "kind": "Service", "metadata": md("llm"), "spec": {"selector": me["matchLabels"], "ports": [{"port": PORT, "targetPort": PORT}]}},
        {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": md("gateway"), "spec": {
            "replicas": 1 if s["on"] else 0, "strategy": {"type": "Recreate"}, "selector": me,   # one at a time: the budgets are one file
            "template": {
                "metadata": {"labels": {"app": APP}, "annotations": {   # another config is another pod: a budget or a switch is never half in force
                    "edge-mesh/config": hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()}},
                "spec": {
                    "automountServiceAccountToken": False, "enableServiceLinks": False, "affinity": {"nodeAffinity": affinity()}, "terminationGracePeriodSeconds": 10,
                    "securityContext": {"runAsNonRoot": True, "runAsUser": UID, "runAsGroup": UID, "fsGroup": UID, "seccompProfile": {"type": "RuntimeDefault"}},
                    "volumes": [{"name": "config", "secret": {"secretName": "config", "defaultMode": 0o440}}, {"name": "data", "persistentVolumeClaim": {"claimName": "spent"}}],
                    "containers": [
                        {"name": "gateway", "image": image, "args": ["-f", "/config/config.yaml"], "securityContext": quiet, "ports": [{"containerPort": PORT}],
                         "readinessProbe": {"httpGet": {"path": "/healthz/ready", "port": 15021}, "periodSeconds": 2},
                         "volumeMounts": [{"name": "config", "mountPath": "/config", "readOnly": True}, {"name": "data", "mountPath": "/data"}],
                         "resources": {"requests": {"cpu": "20m", "memory": "48Mi"}, "limits": {"cpu": "300m", "memory": "192Mi"}}},
                        # the gateway's image has no shell: the host reads the budgets, and tries a model, from in here (kubectl exec)
                        {"name": "meter", "image": meter, "command": ["sleep", "infinity"], "securityContext": quiet,
                         "resources": {"requests": {"cpu": "1m", "memory": "4Mi"}, "limits": {"cpu": "50m", "memory": "16Mi"}}}]}}}}]
    if cni == "cilium":   # in Cilium an ipBlock never means the pod's own machine, where a host's model often runs. Always there: apply takes no rule away
        items.append({"apiVersion": "cilium.io/v2", "kind": "CiliumNetworkPolicy", "metadata": md("model-on-this-machine"), "spec": {
            "endpointSelector": me, "egress": [{"toEntities": ["host"], "toPorts": [{"ports": [{"port": str(p), "protocol": "TCP"} for p in near]}]}] if near else [{}]}})
    return {"apiVersion": "v1", "kind": "List", "items": items}


def client_side(client: str, key: str) -> dict:
    """In the client's own namespace: its key, and the way to the gateway for the pods that carry the label."""
    md = lambda name: {"name": name, "namespace": home(client), "labels": {CLIENT: client}}   # noqa: E731
    return {"apiVersion": "v1", "kind": "List", "items": [
        {"apiVersion": "v1", "kind": "Secret", "metadata": md(f"llm-{client}"), "data": packed({"key": key, "url": f"http://llm.{NS}.svc.cluster.local:{PORT}/v1"})},
        {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy", "metadata": md("llm-gateway"), "spec": {
            "podSelector": {"matchLabels": {CLIENT: "yes"}}, "policyTypes": ["Egress"],
            "egress": [{"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": NS}}, "podSelector": {"matchLabels": {"app": APP}}}],
                        "ports": [{"port": PORT, "protocol": "TCP"}]}]}}]}


class Cluster:
    def __init__(self, kc: str, run=subprocess.run):
        self.kc, self.run = kc, run

    def __call__(self, *args: str, text: str = "", timeout: int = 60, may_fail: bool = False) -> str:
        try:
            r = self.run([self.kc, *args], input=text, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise LlmError(f"the cluster did not answer ({type(e).__name__})") from None
        if r.returncode and not may_fail:   # an error of kubectl can quote what it was given: only its last line, and never for a Secret
            raise LlmError("the cluster refused it" + ("" if text else ": " + (r.stderr or "").strip()[-300:]))
        return r.stdout if not r.returncode else ""

    def apply(self, what: dict) -> None:
        self("apply", "-f", "-", text=json.dumps(what))

    def meter(self, script: str, text: str = "") -> str:
        return self("exec", "-i", "-n", NS, "deploy/gateway", "-c", "meter", "--", "sh", "-c", script, text=text, timeout=60)


def reachable(s: dict) -> dict:
    """The same, with a provider whose key or name is not there now as one that is off: for what must not wait for it."""
    out = {**s, "providers": dict(s["providers"])}
    for name in {m["provider"] for m in answering(s).values()}:
        try:
            key_of(s["providers"][name])
            way_out({**s, "providers": {name: s["providers"][name]}})
        except LlmError as e:
            print(f"llm: provider {name} does not answer until this is mended: {e}", file=sys.stderr)
            out["providers"][name] = {**s["providers"][name], "on": False}
    return out


def put(cfg: dict, s: dict, kc: Cluster, a) -> None:
    if not kc("get", "namespace", NS, "--ignore-not-found", "-o", "name") and not s["on"]:
        return   # nothing there, and nothing wanted
    what = manifests(cfg, s, a.image, a.meter, a.cni)
    kc("apply", "-f", "-", text=(HERE / "watcher-policy.yaml").read_text())   # the guard before its first pod
    kc.apply(what)
    if s["on"]:
        kc("rollout", "status", "-n", NS, "deploy/gateway", "--timeout=150s", timeout=180)


def spent(kc: Cluster) -> dict:
    """{client: {budget: (used, limit)}} as the gateway counts it."""
    try:
        d = json.loads(kc.meter("wget -q -T 5 -O - http://127.0.0.1:15000/api/budgets/status"))
        out: dict = {}
        for b in d["budgets"]:
            out.setdefault(b["apiKeyName"], {})[b["name"]] = {"used": b["usage"]["used"], "limit": b["limit"]["amount"], "over": b["usage"]["exceeded"]}
        return out
    except (LlmError, ValueError, LookupError, TypeError):
        return {}


def status(cfg: dict, s: dict, kc: Cluster) -> dict:
    ready = bool(s["on"]) and kc("get", "deploy", "gateway", "-n", NS, "--ignore-not-found", "-o", "jsonpath={.status.readyReplicas}", may_fail=True) == "1"
    used = spent(kc) if ready else {}
    return {"on": bool(s["on"]), "ready": ready,
            "names": [{"name": n, "what": v["what"], "provider": (m := s["models"].get(n, {})).get("provider"), "model": m.get("model"),
                       "usd_per_million": m.get("price"), "answers": ready and n in answering(s)} for n, v in cfg["names"].items()],
            "providers": [{"name": n, "on": p["on"], "with_key": bool(p.get("key_file"))} for n, p in sorted(s["providers"].items())],
            "keys": [{"client": c, "names": k["names"], "budgets": used.get(c, {})} for c, k in sorted(s["keys"].items())],
            "house": {"day_usd": str(cfg["house"]["day_usd"]), "given": str(sum((Decimal(k["day_usd"]) for k in s["keys"].values()), Decimal(0)))}}


def told(d: dict) -> str:
    out = ["llm: " + ("off" if not d["on"] else "on" if d["ready"] else "on, but the gateway is not ready")]
    for n in d["names"]:
        out.append(f"  {n['name']}: " + (f"{n['model']} at {n['provider']}, {' / '.join(n['usd_per_million'])} USD per million tokens in / out" + ("" if n["answers"] else " (does not answer now)")
                                         if n["model"] else "no model"))
    out += [f"  provider {p['name']}: {'on' if p['on'] else 'off'}{', with a key' if p['with_key'] else ''}" for p in d["providers"]]
    for k in d["keys"]:
        b = k["budgets"]
        out.append(f"  key {k['client']} ({', '.join(k['names'])}): " + (", ".join(f"{n} {v['used']} of {v['limit']}{' STOPPED' if v['over'] else ''}" for n, v in sorted(b.items())) or "no numbers now"))
    return "\n".join([*out, f"  the keys add up to {d['house']['given']} USD a day; the house's limit is {d['house']['day_usd']}"])


def attempt(state: Path, cfg: dict, s: dict, kc: Cluster, name: str) -> str:
    if name not in answering(s) or not s["on"]:
        raise LlmError(f"{name} does not answer now (mesh host llm status)")
    try:
        key = (state / "llm" / "host.key").read_text().strip()
    except OSError:
        raise LlmError("the host has no key: mesh host llm key host") from None
    body = json.dumps({"model": name, "messages": [{"role": "user", "content": "Say hello in five words."}]})
    got = kc.meter(f"IFS= read -r k; IFS= read -r b; wget -q -T 40 -O - --header \"Authorization: Bearer $k\" --header 'Content-Type: application/json' --post-data \"$b\" "
                   f"http://127.0.0.1:{PORT}/v1/chat/completions 2>&1; true", text=f"{key}\n{body}\n")
    try:
        d = json.loads(got)
        return f"{name}: {d['choices'][0]['message']['content']!r}, {d['usage']['prompt_tokens']} tokens in and {d['usage']['completion_tokens']} out"
    except (ValueError, LookupError, TypeError):
        raise LlmError(f"{name}: no answer: {got.strip()[-200:]}") from None


@contextlib.contextmanager
def locked(state: Path):
    (state / "llm").mkdir(mode=0o700, exist_ok=True)
    with open(state / "llm" / ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def change(a, cfg: dict, state: Path, kc: Cluster) -> str:
    s, first = read(state), (a.args or [""])[0]
    want = {"provider": 1, "model": 3, "forget": 1, "key": 1, "unkey": 1, "drop-client": 1, "down": 0}
    if len(a.args) != want.get(a.cmd, len(a.args)) or len(a.args) > 1 and a.cmd in ("on", "off"):
        raise LlmError(f"{a.cmd}: see mesh host llm (poc/llm.py --help)")
    if a.cmd == "provider":
        provider(s, first, a.url, a.key_file)
        say = f"provider {first} written down; now: mesh host llm model <name> {first} <model> --price IN,OUT"
    elif a.cmd == "model":
        model(s, cfg, *a.args, a.price, a.free, a.extra)
        say = f"{first} is answered by {a.args[2]}" + ("" if s["on"] else "; mesh host llm on starts the gateway")
    elif a.cmd == "forget":
        if s["providers"].pop(first, None) is None:
            raise LlmError(f"no provider {first}")
        s["models"] = {n: m for n, m in s["models"].items() if m["provider"] != first}
        say = f"provider {first} and its models forgotten"
    elif a.cmd in ("on", "off"):
        if first and first not in s["providers"]:
            raise LlmError(f"no provider {first}")
        if a.cmd == "on" and not first and not s["models"]:   # before it is written down: a refused `on` must not start with the next model
            raise LlmError("no name has a model yet: mesh host llm provider, then mesh host llm model")
        (s["providers"][first] if first else s)["on"] = a.cmd == "on"
        say = f"{first or 'the gateway'} is {a.cmd}"
    elif a.cmd == "key":
        ns = "" if first == "host" else home(first)
        if ns and not kc("get", "namespace", ns, "--ignore-not-found", "-o", "name"):
            raise LlmError(f"{first} has no namespace here ({ns})")
        key = add_key(s, cfg, first, a.day_usd, a.names)
        manifests(cfg, s, a.image, a.meter, a.cni)
        write(state, s)
        put(cfg, s, kc, a)          # the gateway knows it before the client has it
        if ns:
            kc.apply(client_side(first, key))
        else:
            private_file(state / "llm" / "host.key", key + "\n")
        return f"{first} has a key: {s['keys'][first]['day_usd']} USD a day" + (f", in the Secret llm-{first} of {ns}" if ns else "") + ("" if s["on"] else "; the gateway is off (mesh host llm on)")
    elif a.cmd in ("unkey", "drop-client"):
        had = s["keys"].pop(first, None) is not None
        if not had and first not in s["leaving"]:
            if a.cmd == "drop-client":
                return ""
            raise LlmError(f"{first} has no key")
        s["leaving"] = sorted({*s["leaving"], first})   # until the gateway forgot it too: said again after a failure, it is done again
        write(state, s)
        gone(first, s, kc, state)
        put(cfg, reachable(s), kc, a)
        s["leaving"] = []
        write(state, s)
        return f"the key of {first} does not work any more"
    else:   # down
        kc("delete", "namespace", NS, "--ignore-not-found", "--wait=true", "--timeout=120s", timeout=150)
        clients, s["keys"], s["on"], s["leaving"] = [*s["keys"], *s["leaving"]], {}, False, []
        write(state, s)
        for c in clients:
            gone(c, s, kc, state)
        return "the gateway and every key are gone; the providers stay written down"
    make = reachable(s) if a.cmd in ("off", "forget") else s   # what takes away never waits for another provider that is broken
    manifests(cfg, make, a.image, a.meter, a.cni)   # what cannot be made is refused before it is written down
    write(state, s)
    put(cfg, make, kc, a)
    return say


def gone(client: str, s: dict, kc: Cluster, state: Path) -> None:
    if client == "host":
        (state / "llm" / "host.key").unlink(missing_ok=True)
        return
    kc("delete", "secret", f"llm-{client}", "-n", home(client), "--ignore-not-found", may_fail=True)
    if not any(c != "host" and home(c) == home(client) for c in s["keys"]):   # the robots share a namespace, and its way out
        kc("delete", "networkpolicy", "llm-gateway", "-n", home(client), "--ignore-not-found", may_fail=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["check", "provider", "model", "forget", "on", "off", "key", "unkey", "drop-client", "status", "try", "down"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--state", default="")
    ap.add_argument("--config", default=str(HERE / "llm.yaml"))
    ap.add_argument("--kc", default=str(HERE / "kc"))
    ap.add_argument("--image", default="")
    ap.add_argument("--meter", default="")
    ap.add_argument("--cni", choices=["cilium", "flannel"], default="flannel")
    ap.add_argument("--url", default="")
    ap.add_argument("--key-file")
    ap.add_argument("--price")
    ap.add_argument("--free", action="store_true")
    ap.add_argument("--extra")
    ap.add_argument("--day-usd")
    ap.add_argument("--names")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_intermixed_args(argv)
    try:
        cfg = load(Path(a.config))
        if a.cmd == "check":
            print("llm.yaml: OK")
            return 0
        if not a.state or not Path(a.state).is_dir():
            raise LlmError("--state: the game's state directory")
        state, kc = Path(a.state), Cluster(a.kc)
        if a.cmd == "status":
            d = status(cfg, read(state), kc)
            print(json.dumps(d) if a.json else told(d))
        elif a.cmd == "try":
            print("llm: " + attempt(state, cfg, read(state), kc, (a.args or [""])[0]))
        else:
            with locked(state):
                say = change(a, cfg, state, kc)
            if say:
                print("llm: " + say)
        return 0
    except (LlmError, brains.BrainsError, OSError) as e:
        print(f"llm: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
