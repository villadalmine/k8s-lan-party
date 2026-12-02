"""party.py plan (issue #75, part A): consent of both, ports, closing, idempotence. Pure: no cluster, the cluster's JSON is built here."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import party  # noqa: E402

CFG = {"parties": 1, "party_ports": ["8080/TCP", "10666/UDP"]}
NOW = 1000


def ns(name, uid=None, phase="Active", labels=None):
    return {"metadata": {"name": "play-" + name, "uid": uid or "uid-" + name,
                         "labels": {"edge-mesh/participant": name, **(labels or {})}}, "status": {"phase": phase}}


def cm(me, peer, ports="", status="", uid="", nick=None, at=""):
    """A player's consent. The house's (#120) carries a nickname: `<me>-nick` unless one is given ("" for none)."""
    ann = {k: v for k, v in ((party.STATUS, status), (party.PEER_UID, uid)) if v}
    data = {"peer": peer, "ports": ports}
    if peer == party.HOUSE and me != party.HOUSE:
        nick = f"{me}-nick" if nick is None else nick
        if nick:
            data["nick"] = nick
    md = {"name": "party-" + peer, "namespace": "play-" + me, "annotations": ann, **({"creationTimestamp": at} if at else {})}
    return {"metadata": md, "data": data}


def world(nss, cms, nps=(), ends=None):
    return {"namespaces": {"items": list(nss)}, "configmaps": {"items": list(cms)}, "netpols": {"items": list(nps)},
            "ends": ends if ends is not None else {n["metadata"]["name"][5:]: NOW + 600 for n in nss}}


def applied(data, act):
    """The world after the plan: what reconcile() does to the cluster, on the JSON."""
    out = {k: {"items": [dict(o) for o in v["items"]]} for k, v in data.items() if k not in ("ends", "house_clients")}
    out["ends"] = data["ends"]
    if "house_clients" in data:
        out["house_clients"] = data["house_clients"]
    for kind, nsname, name in act["delete"]:
        key = "configmaps" if kind == "configmap" else "netpols"
        out[key]["items"] = [o for o in out[key]["items"] if (o["metadata"]["namespace"], o["metadata"]["name"]) != (nsname, name)]
    for obj in act["apply"]:
        key = "configmaps" if obj["kind"] == "ConfigMap" else "netpols"   # the house's offers are ConfigMaps (docs/LIVE-PAGE.md L8)
        out[key]["items"] = [o for o in out[key]["items"]
                             if (o["metadata"]["namespace"], o["metadata"]["name"]) != (obj["metadata"]["namespace"], obj["metadata"]["name"])]
        out[key]["items"].append({**obj, "metadata": {**obj["metadata"], "annotations": {}}} if key == "configmaps" else obj)
    for nsname, change in act["label"]:
        n = next(o for o in out["namespaces"]["items"] if o["metadata"]["name"] == nsname)
        labels = dict(n["metadata"]["labels"])
        if change.endswith("-"):
            labels.pop(change[:-1], None)
        else:
            k, v = change.split("="); labels[k] = v
        n["metadata"] = {**n["metadata"], "labels": labels}
    for nsname, name, ann in act["annotate"]:
        c = next(o for o in out["configmaps"]["items"] if (o["metadata"]["namespace"], o["metadata"]["name"]) == (nsname, name))
        c["metadata"] = {**c["metadata"], "annotations": {**c["metadata"]["annotations"], **ann}}
    return out


def settle(data, cfg=CFG, now=NOW):
    act = party.plan(cfg, now, data)
    return applied(data, act), act


def empty(act):
    return not (act["apply"] or act["delete"] or act["label"] or act["annotate"])


class Party(unittest.TestCase):
    def test_nothing_without_consent_or_with_one(self):
        d, act = settle(world([ns("alice"), ns("bob")], []))
        self.assertTrue(empty(act))
        d, act = settle(world([ns("alice"), ns("bob")], [cm("alice", "bob")]))
        self.assertEqual(act["apply"], [])
        self.assertEqual(act["status"], [["alice", "bob", "waiting for bob to accept"]])

    def test_both_consents_open_both_ways_on_common_ports_and_settle(self):
        d, act = settle(world([ns("alice"), ns("bob"), ns("carol")], [cm("alice", "bob"), cm("bob", "alice", "8080/TCP,9090/TCP")]))
        self.assertEqual(sorted(o["metadata"]["namespace"] for o in act["apply"]), ["play-alice", "play-bob"])
        np = next(o for o in act["apply"] if o["metadata"]["namespace"] == "play-alice")
        self.assertEqual(np["spec"]["ingress"][0]["ports"], [{"protocol": "TCP", "port": 8080}])   # 9090 is not in pool.yaml
        self.assertEqual(np["spec"]["ingress"][0]["from"][0]["namespaceSelector"]["matchLabels"],
                         {"kubernetes.io/metadata.name": "play-bob", "party.edge-mesh/alice": "yes"})
        self.assertEqual(sorted(act["label"]), [["play-alice", "party.edge-mesh/bob=yes"], ["play-bob", "party.edge-mesh/alice=yes"]])
        _, again = settle(d)
        self.assertTrue(empty(again), again)   # idempotent

    def test_leave_kick_lease_end_and_off_close_it(self):
        d, _ = settle(world([ns("alice"), ns("bob")], [cm("alice", "bob"), cm("bob", "alice")]))
        left = dict(d, configmaps={"items": [c for c in d["configmaps"]["items"] if c["metadata"]["namespace"] == "play-alice"]})
        after, act = settle(left)
        self.assertIn(["configmap", "play-alice", "party-bob"], act["delete"])
        self.assertEqual(sorted(x[0] for x in act["delete"]), ["configmap", "networkpolicy", "networkpolicy"])
        self.assertTrue(empty(settle(after)[1]))
        kicked = dict(d, namespaces={"items": [ns("alice", labels={"party.edge-mesh/bob": "yes"}), ns("bob", phase="Terminating")]})
        self.assertIn(["configmap", "play-alice", "party-bob"], settle(kicked)[1]["delete"])
        ended = dict(d, ends={"alice": NOW + 600, "bob": NOW})
        self.assertIn(["configmap", "play-alice", "party-bob"], settle(ended)[1]["delete"])
        off, act = settle(d, cfg={**CFG, "parties": 0})
        self.assertEqual([x[0] for x in act["delete"]], ["networkpolicy", "networkpolicy"])   # consents kept
        self.assertEqual({s for _, _, s in act["status"]}, {"off: the host has turned parties off"})

    def test_a_new_player_with_the_same_name_inherits_nothing(self):
        d, _ = settle(world([ns("alice"), ns("bob")], [cm("alice", "bob")]))
        self.assertEqual(d["configmaps"]["items"][0]["metadata"]["annotations"][party.PEER_UID], "uid-bob")
        new = dict(d, namespaces={"items": [ns("alice"), ns("bob", uid="uid-bob-2")]},
                   configmaps={"items": d["configmaps"]["items"] + [cm("bob", "alice")]})
        _, act = settle(new)
        self.assertEqual(act["apply"], [])
        self.assertIn(["configmap", "play-alice", "party-bob"], act["delete"])

    def test_refusals(self):
        _, act = settle(world([ns("alice"), ns("bob")], [cm("alice", "bob", "22/TCP"), cm("bob", "alice", "8080/TCP")]))
        self.assertEqual(act["apply"], [])
        _, act = settle(world([ns("alice")], [cm("alice", "alice"), cm("alice", "bob", "x")]))
        self.assertEqual([s for _, _, s in act["status"]], ["refused: a party needs another player", "refused: ports are <port>/TCP or /UDP, of 8080/TCP,10666/UDP"])
        bad = cm("alice", "bob"); bad["metadata"]["name"] = "party-carol"   # the name must be party-<peer>
        _, act = settle(world([ns("alice"), ns("bob")], [bad, cm("bob", "alice")]))
        self.assertEqual(act["apply"], [])



def watcher(uid="uid-watch", labels=None, phase="Active"):
    """The host's watcher namespace (D6): named watch-host, labelled edge-mesh/watcher=host, no participant label."""
    return {"metadata": {"name": "watch-host", "uid": uid, "labels": {"edge-mesh/watcher": "host", **(labels or {})}},
            "status": {"phase": phase}}


def wcm(peer, ports="", status="", uid=""):
    """The host's consent, in watch-host."""
    c = cm("x", peer, ports, status, uid); c["metadata"]["namespace"] = "watch-host"
    return c


class Watcher(unittest.TestCase):
    """D6 (#101): the host watches through a party like any peer, as `watch-host`, with the owner's consent."""

    def test_both_consents_open_the_watcher_namespace_and_settle(self):
        d, act = settle(world([ns("alice"), watcher()], [cm("alice", "watch-host"), wcm("alice")]))
        self.assertEqual(sorted(o["metadata"]["namespace"] for o in act["apply"]), ["play-alice", "watch-host"])
        np = next(o for o in act["apply"] if o["metadata"]["namespace"] == "play-alice")
        self.assertEqual(np["metadata"]["name"], "party-watch-host")
        self.assertEqual(np["spec"]["ingress"][0]["from"][0]["namespaceSelector"]["matchLabels"],
                         {"kubernetes.io/metadata.name": "watch-host", "party.edge-mesh/alice": "yes"})
        self.assertEqual(sorted(act["label"]), [["play-alice", "party.edge-mesh/watch-host=yes"], ["watch-host", "party.edge-mesh/alice=yes"]])
        self.assertEqual(act["status"], [["alice", "watch-host", "active: ports 8080/TCP,10666/UDP"],
                                         ["watch-host", "alice", "active: ports 8080/TCP,10666/UDP"]])
        _, again = settle(d)
        self.assertTrue(empty(again), again)

    def test_the_host_alone_opens_nothing(self):
        _, act = settle(world([ns("alice"), watcher()], [wcm("alice")]))
        self.assertEqual(act["apply"], [])
        self.assertEqual(act["status"], [["watch-host", "alice", "waiting for alice to accept"]])

    def test_an_owner_consent_waits_for_a_watcher(self):
        _, act = settle(world([ns("alice")], [cm("alice", "watch-host")]))
        self.assertEqual(act["apply"], [])
        self.assertEqual(act["status"], [["alice", "watch-host", "waiting: the host has no watcher yet (watch-host)"]])

    def test_the_watcher_has_no_lease_but_the_owner_has(self):
        d, _ = settle(world([ns("alice"), watcher()], [cm("alice", "watch-host"), wcm("alice")], ends={"alice": NOW + 600}))
        self.assertEqual(len(d["netpols"]["items"]), 2)   # no lease entry for watch-host: still active
        _, act = settle(dict(d, ends={"alice": NOW}))
        self.assertIn(["configmap", "watch-host", "party-alice"], act["delete"])
        self.assertIn(["configmap", "play-alice", "party-watch-host"], act["delete"])

    def test_the_owner_leaving_closes_it(self):
        d, _ = settle(world([ns("alice"), watcher()], [cm("alice", "watch-host"), wcm("alice")]))
        left = dict(d, configmaps={"items": [c for c in d["configmaps"]["items"] if c["metadata"]["namespace"] == "watch-host"]})
        _, act = settle(left)
        self.assertIn(["configmap", "watch-host", "party-alice"], act["delete"])
        self.assertIn(["networkpolicy", "watch-host", "party-alice"], act["delete"])

    def test_a_new_watcher_namespace_inherits_nothing(self):
        # down + init gives watch-host a new UID: the owner's consent to the old one is deleted, as for a player of the same name
        d, _ = settle(world([ns("alice"), watcher()], [cm("alice", "watch-host"), wcm("alice")]))
        new = dict(d, namespaces={"items": [ns("alice", labels={"party.edge-mesh/watch-host": "yes"}), watcher(uid="uid-watch-2")]},
                   configmaps={"items": [c for c in d["configmaps"]["items"] if c["metadata"]["namespace"] == "play-alice"]})
        _, act = settle(new)
        self.assertIn(["configmap", "play-alice", "party-watch-host"], act["delete"])
        self.assertEqual([o for o in act["apply"]], [])

    def test_the_name_cannot_be_taken_by_a_player(self):
        # a player namespace play-watch-host, however labelled, is not the watcher, and its consents count for nobody
        fake = ns("watch-host")
        _, act = settle(world([ns("alice"), fake], [cm("alice", "watch-host"), cm("watch-host", "alice")]))
        self.assertEqual(act["apply"], [])
        self.assertEqual(act["status"], [["alice", "watch-host", "waiting: the host has no watcher yet (watch-host)"]])
        # nor is a namespace called watch-host without the host's label
        bare = watcher(); bare["metadata"]["labels"] = {"edge-mesh/participant": "watch-host"}
        _, act = settle(world([ns("alice"), bare], [cm("alice", "watch-host"), wcm("alice")]))
        self.assertEqual(act["apply"], [])


FAKE_KC = r"""#!/usr/bin/env python3
import json, os, sys
open(os.environ["FAKE_LOG"], "a").write(" ".join(sys.argv[1:]) + "\n")
data = json.load(open(os.environ["FAKE_WORLD"]))
if sys.argv[1] == "get":
    kind = {"namespaces": "namespaces", "configmaps": "configmaps", "networkpolicies": "netpols"}[sys.argv[2]]
    print(json.dumps(data[kind]))
"""


class ReadOnlyList(unittest.TestCase):
    """`party list --read-only --json` (the host console, issue #86): only `kubectl get`, never a reconcile."""

    def setUp(self):
        import json, os, tempfile
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        kc = self.tmp / "kc"
        kc.write_text(FAKE_KC)
        kc.chmod(0o755)
        cfg = self.tmp / "pool.yaml"
        cfg.write_text("parties: 1\nparty_ports: [8080/TCP, 10666/UDP]\n")
        # both agreed and nothing is open yet: a reconcile would apply NetworkPolicies and labels
        w = world([ns("ana"), ns("beto")], [cm("ana", "beto", "8080/TCP"), cm("beto", "ana", "8080/TCP")])
        (self.tmp / "world.json").write_text(json.dumps(w))
        self.log = self.tmp / "calls"
        os.environ.update(FAKE_LOG=str(self.log), FAKE_WORLD=str(self.tmp / "world.json"))
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in ("FAKE_LOG", "FAKE_WORLD")])
        cert = self.tmp / "nebula-cert"   # every lease ends an hour after the epoch, long after NOW
        cert.write_text('#!/bin/sh\necho \'[{"details": {"notAfter": "1970-01-01T01:00:00Z"}}]\'\n')
        cert.chmod(0o755)
        for n in ("ana", "beto"):
            (self.tmp / "bundles" / n).mkdir(parents=True)
            (self.tmp / "bundles" / n / "host.crt").write_text(n)
        self.args = ["--config", str(cfg), "--bundles", str(self.tmp / "bundles"), "--nebula-cert", str(cert), "--kc", str(kc),
                     "--now", str(NOW)]

    def run_main(self, *argv):
        import contextlib, io
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = party.main([*argv, *self.args])
        return code, out.getvalue()

    def test_read_only_gets_only(self):
        import json
        code, out = self.run_main("list", "--read-only", "--json")
        self.assertEqual(code, 0)
        rows = json.loads(out)
        self.assertEqual(sorted(r["player"] for r in rows), ["ana", "beto"])
        verbs = {line.split()[0] for line in self.log.read_text().splitlines()}
        self.assertEqual(verbs, {"get"})

    def test_plain_list_still_reconciles(self):
        self.run_main("list")
        self.assertIn("apply", self.log.read_text())

    def test_flags_only_with_list(self):
        self.assertEqual(self.run_main("reconcile", "--read-only")[0], 2)
        self.assertEqual(self.run_main("end", "ana", "beto", "--json")[0], 2)


def house(open_=True, uid="uid-house", phase="Active", label="host"):
    """The house match's namespace (docs/LIVE-PAGE.md L1): named house, labelled edge-mesh/house=host (and the watcher guard's label)."""
    labels = {"edge-mesh/house": label, "edge-mesh/watcher": "host", **({party.HOUSE_OPEN: "yes"} if open_ else {})}
    return {"metadata": {"name": "house", "uid": uid, "labels": labels}, "status": {"phase": phase}}


def hcm(peer, status=""):
    c = cm("x", peer, "", status); c["metadata"]["namespace"] = "house"
    return c


def offers(act):
    return sorted(o["data"]["peer"] for o in act["apply"] if o["kind"] == "ConfigMap")


class House(unittest.TestCase):
    """docs/LIVE-PAGE.md L8 (LV09): the open house offers a party to every player; only the player's own accept opens it."""

    def test_an_open_house_offers_to_every_player_and_nothing_opens(self):
        d, act = settle(world([ns("alice"), ns("bob"), house()], []))
        self.assertEqual(offers(act), ["alice", "bob"])
        self.assertFalse([o for o in act["apply"] if o["kind"] == "NetworkPolicy"])   # one consent opens nothing (LV09)
        d, act = settle(d)
        self.assertEqual(offers(act), [])                                                # offered once
        self.assertEqual(act["status"], [["house", "alice", "waiting for alice to accept"], ["house", "bob", "waiting for bob to accept"]])
        self.assertFalse([o for o in act["apply"] if o["kind"] == "NetworkPolicy"])

    def test_the_player_accepting_opens_it(self):
        d, _ = settle(world([ns("alice"), house()], []))
        d["configmaps"]["items"].append(cm("alice", "house"))
        d, act = settle(d)
        np = next(o for o in act["apply"] if o["metadata"]["namespace"] == "play-alice")
        self.assertEqual(np["metadata"]["name"], "party-house")
        self.assertIn(["alice", "house", "active: ports 8080/TCP,10666/UDP"], act["status"])
        _, again = settle(d)
        self.assertTrue(empty(again), again)

    def test_120_the_house_opens_only_under_a_good_unique_nickname_and_names_who_plays(self):
        """#120: no nickname, a reserved one, a player's name or one already taken opens nothing; the views are of those who play."""
        players = [ns("alice"), ns("bob"), ns("carol"), ns("dave"), ns("erin"), house()]
        cms = [cm("alice", "house", nick="eagle", at="2026-12-01T10:00:00Z"),
               cm("bob", "house", nick="eagle", at="2026-12-01T10:05:00Z"),       # taken: alice accepted first
               cm("carol", "house", nick="", at="2026-12-01T10:00:00Z"),          # an accept from before #120
               cm("dave", "house", nick="alice", at="2026-12-01T10:00:00Z"),      # another player's name
               cm("erin", "house", nick="robot-a", at="2026-12-01T10:00:00Z")]    # a robot's
        d, act = settle(world(players, cms))
        d, act = settle(d)
        st = {me: s for me, peer, s in act["status"] if peer == "house"}
        self.assertTrue(st["alice"].startswith("active"), st)
        self.assertIn("the nickname eagle is taken", st["bob"])
        self.assertIn("--nick <nickname>", st["carol"])
        self.assertIn("the nickname alice is a player's name", st["dave"])
        self.assertIn("accept it again", st["erin"])
        self.assertEqual(act["house_views"], [["eagle", "alice"]])
        nps = [np for np in d["netpols"]["items"] if np["metadata"]["namespace"] in ("play-bob", "play-carol", "play-dave", "play-erin")]
        self.assertEqual(nps, [])                                                  # nothing opens for them
        hs = {peer: s for me, peer, s in act["status"] if me == "house"}
        self.assertEqual(hs["bob"], "waiting for bob's nickname")

    def test_120_an_earlier_accept_cannot_take_over_a_nickname_in_play(self):
        d, _ = settle(world([ns("alice"), ns("bob"), house()], [cm("alice", "house", nick="first", at="2026-12-01T10:00:00Z"),
                                                               cm("bob", "house", nick="eagle", at="2026-12-01T10:05:00Z")]))
        d, act = settle(d)
        self.assertEqual(act["house_views"], [["eagle", "bob"], ["first", "alice"]])
        held = next(c for c in d["configmaps"]["items"] if c["metadata"]["name"] == "party-bob" and c["metadata"]["namespace"] == "house")
        self.assertEqual(held["metadata"]["annotations"][party.NICK_HELD], "eagle")    # on the house's half: no player writes there
        alice = next(c for c in d["configmaps"]["items"] if c["metadata"]["namespace"] == "play-alice")
        alice["data"] = {**alice["data"], "nick": "eagle"}                              # alice accepts again under bob's nickname
        alice["metadata"]["annotations"] = {**alice["metadata"]["annotations"], party.NICK_HELD: "eagle"}   # and forges her own half
        d, act = settle(d)
        st = {me: s for me, peer, s in act["status"] if peer == "house"}
        self.assertIn("the nickname eagle is taken", st["alice"])
        self.assertTrue(st["bob"].startswith("active"), st)
        self.assertEqual(act["house_views"], [["eagle", "bob"]])

    def test_120_a_refused_accept_gives_up_the_nickname_it_held(self):
        """PR #147 review: alice plays as eagle, accepts again as bob (refused), carol takes eagle; alice cannot take it back."""
        def accept(d, who, nick):
            c = next((c for c in d["configmaps"]["items"] if c["metadata"]["namespace"] == "play-" + who), None)
            if c is None:
                d["configmaps"]["items"].append(cm(who, "house", nick=nick, at=f"2026-12-01T09:0{len(who)}:00Z"))
            else:
                c["data"] = {**c["data"], "nick": nick}
            for _ in range(2):
                d, act = settle(d)
            return d, act
        d, _ = settle(world([ns("alice"), ns("bob"), ns("carol"), house()], []))
        d, act = accept(d, "alice", "eagle")
        self.assertEqual(act["house_views"], [["eagle", "alice"]])
        d, act = accept(d, "alice", "bob")
        self.assertEqual(act["house_views"], [])
        d, act = accept(d, "carol", "eagle")
        self.assertEqual(act["house_views"], [["eagle", "carol"]])
        d, act = accept(d, "alice", "eagle")
        self.assertEqual(act["house_views"], [["eagle", "carol"]])
        self.assertIn("is taken", {me: s for me, peer, s in act["status"] if peer == "house"}["alice"])

    def test_120_a_nickname_is_15_characters_at_most(self):
        """Odamex keeps 15 characters of a name: a longer nickname would never be followed."""
        d, act = settle(world([ns("alice"), house()], [cm("alice", "house", nick="a" * 16)]))
        d, act = settle(d)
        self.assertEqual(act["house_views"], [])
        d, act = settle(world([ns("alice"), ns("bob-the-long-name"), house()], [cm("alice", "house", nick="bob-the-long-na")]))
        d, act = settle(d)
        self.assertEqual(act["house_views"], [])                                         # bob's name as the game shows it (15)
        d, act = settle(world([ns("alice"), house()], [cm("alice", "house", nick="a" * 15)]))
        d, act = settle(d)
        self.assertEqual(act["house_views"], [["a" * 15, "alice"]])

    def test_120_a_player_who_leaves_is_no_longer_a_view(self):
        d, _ = settle(world([ns("alice"), house()], [cm("alice", "house", nick="eagle")]))
        d, act = settle(d)
        self.assertEqual(act["house_views"], [["eagle", "alice"]])
        d["configmaps"]["items"] = [c for c in d["configmaps"]["items"] if c["metadata"]["namespace"] != "play-alice"]
        d, act = settle(d)
        d, act = settle(d)
        self.assertEqual(act["house_views"], [])

    def test_a_closed_house_offers_nothing_and_withdraws(self):
        _, act = settle(world([ns("alice"), house(open_=False)], []))
        self.assertEqual(offers(act), [])
        d, _ = settle(world([ns("alice"), house()], [cm("alice", "house")]))
        d, _ = settle(d)
        d["namespaces"]["items"] = [ns("alice"), house(open_=False)]
        _, act = settle(d)
        self.assertIn(["configmap", "house", "party-alice"], act["delete"])
        self.assertIn(["networkpolicy", "house", "party-alice"], act["delete"])

    def test_reopening_asks_again(self):
        # PR #117 review: close then open must not reopen a party on the player's old accept
        d, _ = settle(world([ns("alice"), house()], [cm("alice", "house")]))
        d, _ = settle(d)
        d["namespaces"]["items"] = [ns("alice"), house(open_=False)]
        d, act = settle(d)
        self.assertIn(["configmap", "play-alice", "party-house"], act["delete"])
        d["namespaces"]["items"] = [ns("alice"), house()]
        for _ in range(3):
            d, act = settle(d)
            self.assertFalse([o for o in act["apply"] if o["kind"] == "NetworkPolicy"], act["apply"])

    def test_no_offer_without_the_hosts_label_nor_to_an_ended_lease_nor_with_parties_off(self):
        _, act = settle(world([ns("alice"), house(label="alice")], []))
        self.assertEqual(offers(act), [])                                                # a namespace called house is not the house
        _, act = settle(world([ns("alice"), house()], [], ends={"alice": NOW}))
        self.assertEqual(offers(act), [])
        _, act = settle(world([ns("alice"), house()], []), cfg={**CFG, "parties": 0})
        self.assertEqual(offers(act), [])

    def test_a_player_cannot_be_the_house(self):
        fake = ns("house")                                                               # play-house, labelled participant=house
        _, act = settle(world([ns("alice"), fake], [cm("alice", "house")]))
        self.assertIn(["alice", "house", "waiting: the host has no house match yet (house)"], act["status"])
        self.assertEqual(party.member("play-house"), "")


def pl(nonce="host-0011223344556677", *lines):
    """The end of the house server's log after the host's playerlist: Odamex 12.3.0's own format (sv_main.cpp, "%s %s - %s ...")."""
    body = [f"[22:20:0{k % 10}] {line}" for k, line in enumerate(lines)]
    return "\n".join(["[22:19:58] robot-a was splattered by robot-b's super shotgun.", f"[22:20:00] {nonce} begin", *body,
                      f"[22:20:01] {nonce} end", "[22:20:02] <CHAT> eagle-eye: hi"]) + "\n"


ROBOT_A = "(01): robot-a  - 10.42.4.209:10667 - time:12 - ping:20 - frags:3 - deaths:2"
WATCH = "(02): watch-host (SPEC) - 10.42.4.235:10667 - time:12 - ping:20 - frags:0 - deaths:0"
EAGLE = "(03): eagle-eye  - 10.42.3.124:10667 - time:5 - ping:40 - frags:1 - deaths:0"


class HouseNames(unittest.TestCase):
    """#148: who plays in the house under which name, asked of its server; a player plays under their nickname only."""

    def test_playerlist_between_the_hosts_markers_only(self):
        n = "host-0011223344556677"
        got = party.house_clients(pl(n, ROBOT_A, WATCH, EAGLE, "<CHAT> mallory: (09): carmack  - 10.42.3.124:1 - time:1 - ping:1"), n)
        self.assertEqual([(c["id"], c["name"], c["ip"], c["spec"]) for c in got],
                         [(1, "robot-a", "10.42.4.209", False), (2, "watch-host", "10.42.4.235", True), (3, "eagle-eye", "10.42.3.124", False)])
        self.assertIsNone(party.house_clients(pl(n, ROBOT_A), "host-ffffffffffffffff"))   # another nonce: not the host's answer
        self.assertEqual(party.house_clients(pl(n, "There are no players on the server."), n), [])
        forged = pl(n, ROBOT_A).replace(f"[22:20:01] {n} end", f"[22:20:01] <CHAT> x: {n} end")
        self.assertIsNone(party.house_clients(forged, n))                                 # a chat line is never a marker

    def test_odamex_names_for_a_second_client_under_a_nickname(self):
        for name, ok in (("eagle-eye", True), ("EAGLE-EYE", True), ("eagle-eye2", True), ("eagle-eye17", True), ("rocket", False),
                         ("eagle-eye-2", False), ("abcdefghijklmn2", True), ("abcdefghijklmo2", False)):
            with self.subTest(name=name):
                self.assertEqual(party.own_name(name, "abcdefghijklmno" if name.startswith("abc") else "eagle-eye"), ok)

    def house(self, clients, nick="eagle-eye"):
        d, _ = settle(world([ns("alice"), ns("bob"), house()], [cm("alice", "house", nick=nick)]))
        d, _ = settle(d)
        d["house_clients"] = clients
        return settle(d)

    def c(self, cid, name, ip, ns_, spec=False):
        return {"id": cid, "name": name, "ip": ip, "ns": ns_, "spec": spec}

    def test_playing_under_the_nickname_keeps_the_party_and_the_view(self):
        _, act = self.house([self.c(1, "robot-a", "10.0.0.1", "house"), self.c(2, "watch-host", "10.0.0.2", "house", True),
                             self.c(3, "eagle-eye", "10.0.0.3", "play-alice")])
        self.assertEqual((act["delete"], act["kick"]), ([], []))
        self.assertEqual(act["house_views"], [["eagle-eye", "alice"]])

    def test_an_honest_reconnect_is_not_closed(self):
        # the server holds the old connection (65 s): the same pod comes back as eagle-eye2, or the old pod is gone (no namespace)
        _, act = self.house([self.c(3, "eagle-eye", "10.0.0.3", "play-alice"), self.c(4, "eagle-eye2", "10.0.0.3", "play-alice")])
        self.assertEqual((act["delete"], act["kick"]), ([], []))
        _, act = self.house([self.c(3, "eagle-eye", "10.0.0.9", ""), self.c(4, "eagle-eye2", "10.0.0.3", "play-alice")])
        self.assertEqual((act["delete"], act["kick"]), ([], []))

    def test_another_name_or_two_pods_close_the_party_and_kick(self):
        for clients, why, kicked in (
                ([self.c(5, "robot-a", "10.0.0.3", "play-alice")], "as robot-a, not as your nickname eagle-eye", [5]),
                ([self.c(5, "bob", "10.0.0.3", "play-alice")], "as bob, not as your nickname eagle-eye", [5]),
                ([self.c(5, "Eagle Eye!", "10.0.0.3", "play-alice")], "as another name", [5]),
                ([self.c(3, "eagle-eye", "10.0.0.3", "play-alice"), self.c(6, "eagle-eye2", "10.0.0.4", "play-alice")],
                 "two game clients of yours", [3, 6])):
            with self.subTest(clients=clients):
                _, act = self.house(clients)
                self.assertIn(["configmap", "play-alice", "party-house"], act["delete"])
                self.assertTrue(any(why in s and "accept again" in s for s in act["say"]), act["say"])
                self.assertEqual([k[0] for k in act["kick"]], kicked)
                self.assertEqual(act["house_views"], [])

    def test_a_client_of_a_namespace_without_a_house_party_is_kicked(self):
        _, act = self.house([self.c(3, "eagle-eye", "10.0.0.3", "play-alice"), self.c(7, "rocket", "10.0.0.5", "play-bob")])
        self.assertEqual(act["kick"], [[7, "not in the house match"]])
        self.assertEqual(act["delete"], [])

    def test_a_view_only_for_who_plays_and_nothing_enforced_when_the_server_does_not_answer(self):
        _, act = self.house([self.c(1, "robot-a", "10.0.0.1", "house")])
        self.assertEqual((act["delete"], act["kick"], act["house_views"]), ([], [], []))   # accepted, not in the game yet
        _, act = self.house([self.c(3, "eagle-eye", "10.0.0.3", "play-alice", True)])
        self.assertEqual(act["house_views"], [])                                            # a spectator is not playing
        _, act = self.house(None)
        self.assertEqual((act["delete"], act["kick"], act["house_views"]), ([], [], [["eagle-eye", "alice"]]))
        self.assertTrue(any("did not answer playerlist" in s for s in act["say"]))

    def test_a_numbered_name_that_is_another_players_nickname_or_name_is_not_ones_own(self):
        # review of #151: alice holds doomguy9, bob doomguy99; alice's client as doomguy99 is bob's nickname, not alice's reconnect
        # and alice holding rocket, playing as rocket2: Odamex's numbered form of her nickname, but the name of the player rocket2
        for nick, other, name in (("doomguy9", "doomguy99", "doomguy99"), ("rocket", "eagle-eye", "rocket2")):
            with self.subTest(name=name):
                d, _ = settle(world([ns("alice"), ns("bob"), ns("rocket2"), house()],
                                    [cm("alice", "house", nick=nick), cm("bob", "house", nick=other)]))
                d, _ = settle(d)
                d["house_clients"] = [self.c(3, name, "10.0.0.3", "play-alice")]
                _, act = settle(d)
                self.assertIn(["configmap", "play-alice", "party-house"], act["delete"])
                self.assertEqual(act["kick"], [[3, "not your nickname"]])
                self.assertNotIn([other, "bob"], act["house_views"])

    def test_a_refused_nickname_is_not_ones_own(self):
        d, _ = settle(world([ns("alice"), ns("bob"), house()], [cm("alice", "house", nick="eagle-eye", at="1"),
                                                                 cm("bob", "house", nick="eagle-eye", at="2")]))
        d, _ = settle(d)
        d["house_clients"] = [self.c(3, "eagle-eye", "10.0.0.3", "play-alice"), self.c(4, "eagle-eye2", "10.0.0.4", "play-bob")]
        _, act = settle(d)
        self.assertEqual(act["kick"], [[4, "not in the house match"]])   # bob's nickname was refused: he is not in the house match

    def test_the_host_asks_the_server_through_its_console_and_reads_the_answer(self):
        import os, stat, tempfile, types
        d = tempfile.mkdtemp()
        kc = os.path.join(d, "kubectl")
        # a fake kubectl: the exec runs the real shell command against a fake pod (a fifo-less dir: no /tmp/console -> exit 7), or answers
        with open(kc, "w") as f:
            f.write("""#!/bin/sh
case "$1" in
exec) shift; while [ "$1" != "--" ]; do shift; done; shift; shift; shift
      printf '%s' "$1" > "$KCDIR/cmd"; [ -f "$KCDIR/nofifo" ] && exit 7
      nonce=$(sed -n "s/.*'echo \\(host-[0-9a-f]*\\) begin'.*/\\1/p" "$KCDIR/cmd")
      printf '[22:20:00] %s begin\\n[22:20:00] (03): eagle-eye  - 10.42.3.124:10667 - time:5 - ping:40 - frags:1 - deaths:0\\n[22:20:00] %s end\\n' "$nonce" "$nonce" ;;
get) printf '{"items":[{"metadata":{"namespace":"play-alice"},"spec":{},"status":{"podIP":"10.42.3.124","phase":"Running"}}]}' ;;
esac
""")
        os.chmod(kc, os.stat(kc).st_mode | stat.S_IEXEC)
        os.environ["KCDIR"] = d
        try:
            got = party.observe_house(types.SimpleNamespace(kc=kc))
            cmd = open(os.path.join(d, "cmd")).read()
            self.assertIn("> /tmp/console", cmd)
            self.assertIn("tail -c 65536 /tmp/server.log", cmd)          # the answer is read, not commented out
            self.assertEqual(got, [{"id": 3, "name": "eagle-eye", "ip": "10.42.3.124", "spec": False, "ns": "play-alice"}])
            open(os.path.join(d, "nofifo"), "w").close()
            self.assertIsNone(party.observe_house(types.SimpleNamespace(kc=kc)))   # a server before #148: nothing enforced
        finally:
            os.environ.pop("KCDIR", None)

if __name__ == "__main__":
    unittest.main()
