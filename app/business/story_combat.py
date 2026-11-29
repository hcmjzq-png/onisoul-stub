"""Versioned story-only PvE policy; original monster HP/name/voice/image retained."""
from __future__ import annotations

from random import Random

from app.business.combat_rules import Fighter, POSITIONS, SkillBattleMode
from app.business.story_battle_replay import StoryFormation, StoryReplayCombat, battle_record


class StoryCombat(StoryFormation):
    def resolve(self, player: dict, source: dict, config: dict, seed: str, now: int) -> dict:
        fighters, cards = self.formation(player)
        # Installed story rows currently only contain HP/presentation. Keep the
        # versioned local policy for absent stats; never infer them from HP.
        enemy = {key: source.get(key, box["value"]) for key, box in config["enemy"].items()}
        monster = Fighter("defender", "monster", {k: enemy[k] for k in ("atk", "def", "int")},
                          enemy["attribute"], enemy["category"], sex=source.get("sex", ""))
        monster_skills = source.get("skills", [])
        if isinstance(monster_skills, dict):
            monster_skills = monster_skills.values()
        monster.skills = [(self.definition("monsterSkill", skill), 1) for skill in monster_skills
                          if skill not in (None, "", "none", "empty")]
        faction = self.definition("country_setting", player["entity"]["country"])["attribute"]
        combat = StoryReplayCombat(fighters, [monster], Random(seed), mode=SkillBattleMode.STORY_MONSTER,
                                   attributes={"attacker": faction, "defender": monster.attribute})
        initial, initial_enemy = combat.total("attacker"), dict(monster.stats)
        max_hp, start_hp = source["maxHp"], sum(initial.values())
        hp, player_hp = max_hp, start_hp
        combat.health.update(attacker=(player_hp, start_hp), defender=(hp, max_hp))
        combat.add("beginBattle")
        combat.apply_faction_bonus(faction, self.definition("commonEffect", "effect_00001_01"))
        combat.phase("battle", fighters, [monster])
        for fighter in fighters:
            cards[fighter.position]["work"] = dict(fighter.stats, tactics=fighter.tactics["id"] if fighter.tactics else "empty")
        hits, counters, decisions = dict.fromkeys(POSITIONS, 0), dict.fromkeys(POSITIONS, 0), {}
        for turn in range(config["maxTurns"]):
            combat.add("beginTurn", turn=turn)
            for fighter in fighters:
                order = fighter.position
                combat.add("beginRound", roundNumber=order, attacker=order, defender="monster",
                           attackerParam=dict(fighter.stats), defenderParam=dict(monster.stats))
                combat.add("beginPlayer")
                combat.turn(fighter, monster)
                damage, critical = fighter.hit(monster, combat.rng)
                hits[order] += damage
                # The PC consumer subtracts damage itself, including negative
                # HP for the second overkill bar. Finish the current formation
                # pass after the killing hit, with no attacks from a dead boss.
                hp -= damage
                combat.health["defender"] = max(0, hp), max_hp
                combat.add("playerAttack", turn=turn, round=order, damage=damage, critical=critical,
                           coef={}, additionalDamage={})
                combat.add("endPlayer")
                if hp > 0:
                    combat.add("beginMonster")
                    combat.turn(monster, fighter)
                    damage, critical = monster.hit(fighter, combat.rng)
                    counters[order] += damage
                    player_hp = max(0, combat.health["attacker"][0] - damage)
                    combat.health["attacker"] = player_hp, start_hp
                    combat.add("monsterAction", detail={"action": "attack", order: damage, "critical": critical})
                    combat.add("endMonster")
                player_hp = combat.health["attacker"][0]
                decisions[order] = "attacker" if hp <= 0 and not fighter.forced_defeat else "defender"
                combat.add("endRound")
                if player_hp == 0:
                    break
            combat.add("endTurn")
            if hp <= 0 or player_hp == 0:
                break
        winner = "attacker" if hp <= 0 and player_hp > 0 else "defender"
        combat.add("endBattle", winner=winner)
        entity = player["entity"]
        name = self.message("monsterMessage", source["name"])
        monster_card = dict(initial_enemy, id=config["monsterId"], name=name, level=source.get("level", 1),
                            category=enemy["category"], attribute=enemy["attribute"], maxHp=max_hp,
                            voice=source["voice"], images=source["images"],
                            skills={str(i): row["id"] for i, (row, _) in enumerate(monster.skills)},
                            work=dict(monster.stats, tactics="empty"))
        for key in ("action", "action2", "action2HpRatio", "finishTurn", "finishAction", "attributeCoefAtk", "attributeCoefDef"):
            if key in source:
                monster_card[key] = source[key]
        skill_count = sum(e["event"] == "execSkill" and bool(e["value"].get("owner", {}).get("attacker"))
                          for e in combat.process.values())
        attacker = dict(category="troops", name=entity["username"], level=entity["level"], attribute=faction,
                        country=entity["country"], leaderPosition=fighters[-1].position,
                        maxHp=start_hp, initHp=start_hp, hp=player_hp, defaultTotal=initial,
                        totalParameter=combat.total("attacker"), maxDamage=max(hits.values()),
                        totalDamage=sum(hits.values()), roundDamage=hits, skillCount=skill_count, comboCount=0, characters=cards,
                        positions={order: order for order in POSITIONS})
        defender = dict(category="monster", name=name, level=monster_card["level"], attribute=enemy["attribute"], country="0",
                        leaderPosition="monster", maxHp=max_hp, initHp=max_hp, hp=max(0, hp),
                        defaultTotal=initial_enemy, totalParameter=dict(monster.stats), roundDamage=counters,
                        totalDamage=sum(counters.values()), maxDamage=max(counters.values()),
                        skillCount=combat.skill_count-skill_count, comboCount=0,
                        characters={"monster": monster_card}, positions=dict.fromkeys(POSITIONS, "monster"))
        feed = dict(log=dict(time=str(now), isBot=False, attackerId=entity["playerId"],
                             attackerName=entity["username"], attackerCountryId=entity["country"],
                             defenderId=config["monsterId"], defenderName=name, defenderCountryId="0",
                             winner=winner, decision={}),
                    information=dict(attacker=attacker, defender=defender,
                                     battle=dict(isSettled=True, prevWinner="none", roundDecision=decisions,
                                                 effects={}, usedTactics=combat.used_tactics)),
                    process=combat.process, result=dict(payment={}, bonus={}, record={}, skill={}))
        feed["result"]["record"] = battle_record(player, feed, combat.max_attack)
        return feed
