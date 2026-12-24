import pytest

from brain.builds import all_parts, build_for, cost, game_data, is_secret, leftovers, next_skill, parts, shopping_list
from brain.economy import CARRY, EconomyManager
from brain.telemetry import Tick

HEROES = sorted(game_data()["heroes"])
LION = "npc_dota_hero_lion"


def test_game_data_is_consistent():
    items = game_data()["items"]
    for name in items:
        if parts(name):
            assert cost(name) == sum(cost(p) for p in parts(name)), name
    for hero in HEROES:
        b = build_for(hero)
        for item in (*b.early, *b.core):
            assert item in items and items[item].get("buyable", True) and cost(item) > 0, (hero, item)


def test_shopping_list():
    wand = ["item_magic_stick", "item_branches", "item_branches", "item_recipe_magic_wand"]
    assert shopping_list(["item_magic_wand"], []) == ("item_magic_wand", wand)
    assert shopping_list(["item_magic_wand"], ["item_branches"])[1] == [wand[0], wand[1], wand[3]]
    assert shopping_list(["item_boots", "item_blink"], ["item_boots"]) == ("item_blink", ["item_blink"])
    # boots that went into a finished bigger item aren't bought again
    assert shopping_list(["item_boots", "item_travel_boots"], ["item_travel_boots"]) is None
    assert shopping_list(["item_bracer", "item_bracer"], ["item_bracer"])[0] == "item_bracer"


def test_leftovers_counts_items_rather_than_names():
    assert leftovers(["item_bracer"], ["item_bracer"] * 3 + ["item_gloves"]) == {"item_bracer": 2, "item_gloves": 1}
    assert leftovers(["item_bfury"], ["item_bfury", "item_quelling_blade"]) == {"item_quelling_blade": 1}
    assert leftovers(["item_magic_wand"], ["item_branches"] * 2) == {}


def test_next_skill_follows_the_build_and_copes_with_stale_entries():
    b = build_for(LION)
    assert next_skill(b, {}, {"lion_impale", "lion_mana_drain", "lion_voodoo"}) == "lion_impale"
    assert next_skill(b, {"lion_impale": 1}, {"lion_impale", "lion_mana_drain"}) == "lion_mana_drain"
    assert next_skill(b, {"lion_impale": 1}, {"lion_voodoo"}) == "lion_voodoo"  # the wanted one isn't available
    assert next_skill(b, {}, set()) is None
    # no build for this hero: ultimate first
    axe = build_for("npc_dota_hero_invoker")
    assert next_skill(axe, {}, {axe.abilities[0], axe.abilities[-1]}) == axe.abilities[-1]


class FakeGame:
    """Shop, courier, stash and item combining, as far as the economy needs them."""

    def __init__(self, hero, gold=600):
        self.hero, self.gold, self.t, self.level = hero, gold, -60.0, 1
        self.slots: dict[int, str] = {15: "item_tpscroll"}
        self.courier: list[str] = []
        self.state, self.arrives, self.trip = "base", 0.0, None
        self.at_secret = False
        self.shard = False
        self.home = True
        self.skills: dict[str, int] = {}
        self.points = 1
        self.token = self.result = ""
        self.log: list[str] = []
        self.recipes = sorted(i for i in self.wanted() if parts(i))

    def put(self, item, places):
        for s in places:
            if s not in self.slots:
                self.slots[s] = item
                self.combine()
                return True
        return False

    def combine(self):
        for result in self.recipes:
            need = list(parts(result))
            used = []
            for s in range(CARRY):
                if self.slots.get(s) in need:
                    need.remove(self.slots[s])
                    used.append(s)
            if not need:
                for s in used:
                    del self.slots[s]
                self.slots[min(used)] = result
                return self.combine()

    def wanted(self):
        b = build_for(self.hero)
        goals = {*b.early, *b.core}
        return goals.union(*(all_parts(g) for g in goals))

    def max_level(self, skill):
        d = game_data()["heroes"][self.hero]
        if skill in d["talents"]:
            return 1
        return 3 if skill == d["abilities"][-1] else 4

    def available(self):
        d, out = game_data()["heroes"][self.hero], []
        for i, a in enumerate(d["abilities"]):
            lv, ult = self.skills.get(a, 0), a == d["abilities"][-1]
            if lv < self.max_level(a):
                out.append({"n": a, "l": lv, "up": True, "req": 6 * (lv + 1) if ult else 2 * lv + 1})
            elif lv:
                out.append({"n": a, "l": lv, "up": False})
        for i, a in enumerate(d["talents"]):
            if not self.skills.get(a) and not self.skills.get(d["talents"][i ^ 1]):
                out.append({"n": a, "l": 0, "up": True, "req": 10 + 5 * (i // 2)})
            elif self.skills.get(a):
                out.append({"n": a, "l": 1, "up": False})
        return out

    def tick(self):
        eco = {
            "pts": self.points, "ab": self.available(), "shard": self.shard, "home": 0 if self.home else 9000,
            "it": [{"s": s, "n": n} for s, n in self.slots.items()],
            "cour": {"st": self.state, "secret": 0 if self.at_secret else 5000, "it": [{"s": i, "n": n} for i, n in enumerate(self.courier)]},
        }
        return Tick.from_json({
            "pid": 1, "team": 2, "hero": self.hero, "x": 0, "y": 0, "dota_time": self.t, "hp": 600, "hp_max": 600,
            "obs": {"self": {"lvl": self.level, "gold": self.gold}}, "eco": eco, "inst": self.token, "inst_res": self.result,
        })

    def advance(self, dt):
        self.t += dt
        if self.trip and self.t >= self.arrives:
            trip, self.trip = self.trip, None
            if trip == "secret":
                self.at_secret = True  # still "unknown", as seen live
            elif trip == "return":
                self.state = "base"
            else:
                while self.courier and self.put(self.courier[0], range(CARRY)):
                    self.courier.pop(0)
                self.state, self.trip, self.arrives = "returning", "return", self.t + 20

    def run(self, line):
        token, _, verb, *args = line.split()
        if token == self.token:
            return
        self.token, self.result = token, "ok"
        self.log.append(" ".join([verb, *args]))
        if verb == "level":
            row = next((a for a in self.available() if a["n"] == args[0] and a["up"] and a["req"] <= self.level), None)
            assert row, f"can't learn {args[0]} at level {self.level}"
            assert self.points > 0
            self.skills[args[0]] = self.skills.get(args[0], 0) + 1
            self.points -= 1
        elif verb in ("buy", "cbuy"):
            item = args[0]
            assert cost(item) <= self.gold, "bought without the gold"
            if item == "item_flask" and self.t > 0:
                self.slots[max(range(9)) if all(s in self.slots for s in range(9)) else min(s for s in range(9) if s not in self.slots)] = item
                self.gold -= cost(item)
                return
            if item == "item_aghanims_shard" and self.t < 900:
                self.result = "purchase failed: 33"
                return
            if verb == "cbuy":
                assert is_secret(item) and self.at_secret
                self.courier.append(item)
            else:
                assert not is_secret(item), "secret shop item bought at home"
                if item == "item_aghanims_shard":
                    self.shard = True
                elif item == "item_tpscroll":
                    assert 15 not in self.slots, "bought a second scroll"
                    self.slots[15] = item
                elif not (self.home and self.put(item, range(CARRY))):
                    assert self.put(item, range(9, 15)), "stash overflow"
            self.gold -= cost(item)
        elif verb == "courier":
            self.at_secret = False
            if args[0] == "deliver":
                self.courier += [self.slots.pop(s) for s in range(9, 15) if s in self.slots]
            self.state = {"secret": "unknown", "return": "returning"}.get(args[0], "delivering")
            self.trip, self.arrives = args[0], self.t + 20
        elif verb == "sell":
            self.gold += cost(self.slots.pop(int(args[0]))) // 2
        elif verb == "swap":
            a, b = map(int, args)
            x, y = self.slots.pop(a, None), self.slots.pop(b, None)
            if y: self.slots[a] = y
            if x: self.slots[b] = x


def distinct_builds():
    """One hero per different shopping plan: most heroes without a build share a few."""
    seen = {}
    for hero in HEROES:
        b = build_for(hero)
        seen.setdefault((b.early, b.core), hero)
    return sorted(seen.values())


@pytest.mark.parametrize("hero", HEROES)
def test_every_hero_spends_its_skill_points(hero):
    game, eco = FakeGame(hero, gold=0), EconomyManager("b")
    for level in range(1, 26):
        game.points += level - game.level
        game.level = level
        for _ in range(4):
            line = eco.decide(game.tick())
            if line:
                game.run(line)
            game.t += 1
        assert game.points == 0 or not [a for a in game.available() if a.get("req", 99) <= level], level
    assert game.skills.get(build_for(hero).abilities[-1]) == 3


def test_early_items_are_reused_as_parts():
    """Seen live: Juggernaut bought a second Quelling Blade for his Battle Fury."""
    game, eco = FakeGame("npc_dota_hero_juggernaut"), EconomyManager("b")
    while "item_bfury" not in game.slots.values() and game.t < 2000:
        line = eco.decide(game.tick())
        if line:
            game.run(line)
        game.advance(1.5)
        game.gold += 15
    assert game.log.count("buy item_quelling_blade") == 1


@pytest.mark.parametrize("hero", distinct_builds())
def test_every_build_gets_completed(hero):
    game, eco = FakeGame(hero), EconomyManager("b")
    while game.t < 4200:
        line = eco.decide(game.tick())
        if line:
            game.run(line)
        game.advance(1.5)
        game.gold += 0 if game.t < 0 else 15  # 600 a minute
        game.home = game.t < 0 or game.t % 240 < 15
        level = min(30, 1 + int(max(0, game.t) // 70))
        game.points += level - game.level
        game.level = level
    b = build_for(hero)
    have = {*game.slots.values(), *(["item_aghanims_shard"] if game.shard else [])}
    missing = [i for i in b.core if cost(i) >= 1000 and i not in have and not any(i in all_parts(h) for h in have)]
    assert not missing, (missing, game.slots, game.courier, game.log[-8:])
    assert eco.goal(1) is None
    main = [game.slots.get(s, "") for s in range(6)]
    assert min(map(cost, main)) >= max((cost(game.slots.get(s, "")) for s in (6, 7, 8)), default=0)
    swaps = sum(a.startswith("swap") for a in game.log)
    assert swaps < 40, f"{swaps} swaps"


def test_repeats_an_action_until_confirmed_and_then_moves_on():
    game, eco = FakeGame(LION), EconomyManager("b")
    first = eco.decide(game.tick())
    assert first == "b:i1 do level lion_impale"
    game.t += 0.15
    assert eco.decide(game.tick()) == first  # reply lost
    game.run(first)
    game.t += 0.15
    assert eco.decide(game.tick()).startswith("b:i2 do buy ")


def test_leaves_a_failed_purchase_alone_for_a_while():
    game, eco = FakeGame(LION, gold=170), EconomyManager("b")
    game.points = 0
    item = eco.decide(game.tick()).split()[-1]
    game.token, game.result = "b:i1", "purchase failed: 33"
    tried = []
    for _ in range(10):
        game.t += 0.6
        line = eco.decide(game.tick())
        if line and line.split()[0] != game.token:
            tried.append(line.split()[-1])
            game.token = line.split()[0]
    assert item not in tried
    game.t += 25
    assert eco.decide(game.tick()).endswith(item)


def test_never_asks_for_attribute_bonuses():
    from dataclasses import replace

    t = FakeGame(LION, gold=0).tick()
    only = {**t.eco, "ab": [{"n": "special_bonus_attributes", "l": 0, "up": True, "req": 1}]}
    assert EconomyManager("b").decide(replace(t, eco=only)) is None


def test_waits_longer_after_out_of_stock():
    game, eco = FakeGame(LION, gold=2000), EconomyManager("b")
    game.points, game.t = 0, 200
    assert eco.decide(game.tick()).endswith("buy item_flask")
    game.token, game.result = "b:i1", "purchase failed: 82"
    for dt in (1, 30, 59):
        game.t = 200 + dt
        line = eco.decide(game.tick())
        assert line is None or not line.endswith("item_flask")
        if line:
            game.token, game.result = line.split()[0], "ok"
    game.t = 262
    assert eco.decide(game.tick()).endswith("buy item_flask")


def test_tries_another_skill_when_one_does_not_take():
    game, eco = FakeGame(LION), EconomyManager("b")
    line = eco.decide(game.tick())
    game.token, game.result = line.split()[0], "ok"  # claims success, but the level stays
    game.t += 0.6
    again = eco.decide(game.tick())
    assert " level " in again and again.split()[-1] != line.split()[-1]


def test_keeps_one_healing_salve_while_laning():
    game, eco = FakeGame(LION, gold=2000), EconomyManager("b")
    game.points, game.t = 0, 200
    assert eco.decide(game.tick()).endswith("buy item_flask")
    game.slots[4] = "item_flask"
    game.token, game.result = "b:i1", "ok"
    game.t += 1
    assert not eco.decide(game.tick()).endswith("item_flask")
    late = FakeGame(LION, gold=2000)
    late.points, late.t = 0, 800
    assert not EconomyManager("c").decide(late.tick()).endswith("item_flask")


def test_replaces_a_used_teleport_scroll():
    game, eco = FakeGame(LION, gold=2000), EconomyManager("b")
    game.points, game.t = 0, 900
    del game.slots[15]
    assert eco.decide(game.tick()).endswith("buy item_tpscroll")


def test_buys_the_shard_once_even_if_the_game_never_confirms_it():
    """Seen live: Lion and Wraith King paid for a shard that HasModifier didn't report."""
    game, eco = FakeGame(LION, gold=50000), EconomyManager("b")
    game.t = 1000
    for _ in range(400):
        tick = game.tick()
        tick.eco["shard"] = False
        line = eco.decide(tick)
        if line:
            game.run(line)
        game.advance(1.5)
    assert game.log.count("buy item_aghanims_shard") == 1


def test_a_refused_second_shard_counts_as_owned():
    """After a brain restart, the first answer tells us the bot already has one."""
    game, eco = FakeGame(LION, gold=1400), EconomyManager("b")
    b = build_for(LION)
    game.points, game.t = 0, 1000
    game.slots = {15: "item_tpscroll"} | dict(enumerate([*b.early, "item_tranquil_boots", "item_blink", "item_glimmer_cape"]))
    assert eco.decide(game.tick()).endswith("buy item_aghanims_shard") or eco.goal(1) == "item_aghanims_shard"
    game.token, game.result = "b:i1", "purchase failed: 114"
    game.t += 1
    eco.decide(game.tick())
    assert eco.goal(1) == "item_aether_lens"


def test_sends_an_idle_courier_home_only_once():
    game, eco = FakeGame(LION, gold=0), EconomyManager("b")
    game.points, game.state = 0, "idle"
    assert eco.decide(game.tick()).endswith("courier return")
    game.token, game.result = "b:i1", "ok"
    for _ in range(20):
        game.t += 1
        assert eco.decide(game.tick()) is None


def test_does_not_send_the_courier_to_a_dead_hero():
    game, eco = FakeGame(LION, gold=0), EconomyManager("b")
    game.points, game.slots = 0, {9: "item_boots"}
    t = game.tick()
    assert eco.decide(t).endswith("courier deliver")
    from dataclasses import replace

    assert EconomyManager("c").decide(replace(t, alive=False)) is None
