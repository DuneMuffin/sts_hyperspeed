//
// Fair-information (determinized) combat search built over BattleScumSearcher2.
//

#include "sim/search/FairBattleSearcher.h"

#include "constants/Relics.h"
#include "game/Random.h"
#include "sim/search/BattleScumSearcher2.h"

#include <algorithm>
#include <cmath>
#include <tuple>
#include <unordered_map>

namespace sts::search {

    namespace {

        std::uint64_t splitmix64(std::uint64_t x) {
            x += 0x9E3779B97F4A7C15ULL;
            x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9ULL;
            x = (x ^ (x >> 27)) * 0x94D049BB133111EBULL;
            return x ^ (x >> 31);
        }

        bool isDrawPileSelectState(const BattleContext &bc) {
            if (bc.inputState != InputState::CARD_SELECT) {
                return false;
            }
            const auto task = bc.cardSelectInfo.cardSelectTask;
            return task == CardSelectTask::SECRET_TECHNIQUE
                || task == CardSelectTask::SECRET_WEAPON
                || task == CardSelectTask::SEEK;
        }

        double nonMinionHpRatio(const BattleContext &bc) {
            int curHpTotal = 0;
            int maxHpTotal = 0;
            for (int i = 0; i < bc.monsters.monsterCount; ++i) {
                const auto &m = bc.monsters.arr[i];
                if (!m.hasStatus<MonsterStatus::MINION>() && m.id != MonsterId::INVALID) {
                    curHpTotal += m.curHp;
                    maxHpTotal += m.maxHp;
                }
            }
            if (curHpTotal == 0 || maxHpTotal == 0) {
                return 0.0;
            }
            return static_cast<double>(curHpTotal) / static_cast<double>(maxHpTotal);
        }

        double evaluateLossState(const BattleContext &endBc) {
            const bool couldHaveSpikers = endBc.encounter == MonsterEncounter::THREE_SHAPES
                || endBc.encounter == MonsterEncounter::FOUR_SHAPES;
            const double energyPenalty =
                endBc.energyWasted * -0.2 * (couldHaveSpikers ? 0.0 : 1.0);
            const double drawBonus = endBc.cardsDrawn * 0.03;
            const double aliveScore = static_cast<double>(endBc.monsters.monstersAlive) * -1.0;
            // Omit potionScore on loss so a dying bot never prefers dying with unused potions.
            return (1.0 - nonMinionHpRatio(endBc)) * 10.0
                + aliveScore
                + energyPenalty
                + drawBonus
                + (static_cast<double>(endBc.turn) * 0.2);
        }

        double evaluateDefaultWinState(const BattleContext &endBc) {
            const double potionScore = static_cast<double>(endBc.potionCount) * 4.0;
            return 100.0 * (35.0 + endBc.player.curHp + potionScore - (endBc.turn * 0.01));
        }

        EvalFnc makeTerminalEvalFnc(const TerminalPricingTable &pricing) {
            const bool validPricing =
                pricing.enabled && !pricing.values.empty() && pricing.maxHp > 0
                && pricing.trackedSlots.size() == pricing.trackedPotionIds.size()
                && pricing.trackedSlots.size() <= 5
                && pricing.values.size()
                    >= (1ULL << pricing.trackedSlots.size())
                        * static_cast<std::size_t>(pricing.maxHp + 1);
            if (!validPricing) {
                return [](const BattleContext &endBc) -> double {
                    if (endBc.outcome == Outcome::PLAYER_VICTORY) {
                        return evaluateDefaultWinState(endBc);
                    }
                    return evaluateLossState(endBc);
                };
            }

            const std::size_t nTracked = pricing.trackedSlots.size();
            const std::size_t hpStride = static_cast<std::size_t>(pricing.maxHp + 1);
            return [&pricing, nTracked, hpStride](const BattleContext &endBc) -> double {
                if (endBc.outcome == Outcome::PLAYER_VICTORY) {
                    const int hp = std::clamp(endBc.player.curHp, 0, pricing.maxHp);
                    std::size_t mask = 0;
                    int matched = 0;
                    for (std::size_t b = 0; b < nTracked; ++b) {
                        const int slot = pricing.trackedSlots[b];
                        if (slot >= 0
                            && slot < endBc.potionCapacity
                            && static_cast<int>(endBc.potions[slot]) == pricing.trackedPotionIds[b]) {
                            mask |= (1ULL << b);
                            ++matched;
                        }
                    }
                    const int extraPotions = std::max(0, endBc.potionCount - matched);
                    const int maxHpGain = std::max(0, endBc.player.maxHp - pricing.startMaxHp);
                    return pricing.values[mask * hpStride + static_cast<std::size_t>(hp)]
                        + static_cast<double>(extraPotions) * pricing.extraPotionBonus
                        + static_cast<double>(maxHpGain) * pricing.maxHpBonus
                        - static_cast<double>(endBc.turn) * pricing.turnPenalty;
                }
                return evaluateLossState(endBc);
            };
        }

        bool isDeterministicMoveMonster(MonsterId id) {
            switch (id) {
                case MonsterId::ACID_SLIME_S:
                case MonsterId::SPIKE_SLIME_S:
                case MonsterId::BEAR:
                case MonsterId::ROMEO:
                case MonsterId::BRONZE_AUTOMATON:
                case MonsterId::CULTIST:
                case MonsterId::GREMLIN_WIZARD:
                case MonsterId::FAT_GREMLIN:
                case MonsterId::MAD_GREMLIN:
                case MonsterId::SNEAKY_GREMLIN:
                case MonsterId::SHIELD_GREMLIN:
                case MonsterId::HEXAGHOST:
                case MonsterId::LAGAVULIN:
                case MonsterId::LOOTER:
                case MonsterId::MUGGER:
                case MonsterId::SENTRY:
                case MonsterId::SLIME_BOSS:
                case MonsterId::SPHERIC_GUARDIAN:
                case MonsterId::THE_GUARDIAN:
                case MonsterId::EXPLODER:
                case MonsterId::DAGGER:
                case MonsterId::DONU:
                case MonsterId::DECA:
                case MonsterId::TRANSIENT:
                case MonsterId::CORRUPT_HEART:
                case MonsterId::SPIRE_SHIELD:
                case MonsterId::SPIRE_SPEAR:
                case MonsterId::TORCH_HEAD:
                case MonsterId::POINTY:
                case MonsterId::TASKMASTER:
                    return true;
                default:
                    return false;
            }
        }

        bool isForcedReactiveMove(MMID move) {
            switch (move) {
                case MMID::ACID_SLIME_L_SPLIT:
                case MMID::SPIKE_SLIME_L_SPLIT:
                case MMID::SLIME_BOSS_SPLIT:
                case MMID::THE_GUARDIAN_DEFENSIVE_MODE:
                case MMID::AWAKENED_ONE_REBIRTH:
                case MMID::AWAKENED_ONE_DARK_ECHO:
                case MMID::DARKLING_REGROW:
                case MMID::SHELLED_PARASITE_STUNNED:
                case MMID::SHELLED_PARASITE_FELL:
                case MMID::BYRD_STUNNED:
                case MMID::BYRD_FLY:
                case MMID::BYRD_HEADBUTT:
                case MMID::GENERIC_ESCAPE_MOVE:
                case MMID::THE_CHAMP_ANGER:
                case MMID::THE_CHAMP_EXECUTE:
                case MMID::THE_MAW_DROOL:
                case MMID::TIME_EATER_HASTE:
                    return true;
                default:
                    return false;
            }
        }

        void rerollHiddenMonsterMoves(BattleContext &bc) {
            for (int i = 0; i < bc.monsters.monsterCount; ++i) {
                auto &m = bc.monsters.arr[i];
                if (!m.isAlive() || m.isHalfDead() || m.isEscaping() || m.id == MonsterId::INVALID) {
                    continue;
                }
                if (isDeterministicMoveMonster(m.id) || isForcedReactiveMove(m.moveHistory[0])) {
                    continue;
                }
                const MMID origMove0 = m.moveHistory[0];
                const MMID origMove1 = m.moveHistory[1];
                const int origMisc = m.miscInfo;
                // Undo any miscInfo counter bump from the hidden original roll before resampling.
                if (m.id == MonsterId::BOOK_OF_STABBING
                    && m.moveHistory[0] == MMID::BOOK_OF_STABBING_MULTI_STAB
                    && m.miscInfo > 0) {
                    --m.miscInfo;
                } else if (m.id == MonsterId::THE_CHAMP
                    && m.moveHistory[0] == MMID::THE_CHAMP_DEFENSIVE_STANCE
                    && (m.miscInfo & 0x3) > 0) {
                    --m.miscInfo;
                }
                m.moveHistory[0] = origMove1;
                m.moveHistory[1] = MMID::INVALID;
                m.rollMove(bc);
                if (m.moveHistory[0] == MMID::INVALID) {
                    m.moveHistory[0] = origMove0;
                    m.moveHistory[1] = origMove1;
                    m.miscInfo = origMisc;
                }
            }
        }

    }  // namespace

    BattleContext determinizeBattleContext(const BattleContext &src, std::uint64_t detSeed) {
        BattleContext bc(src);

        // Strip and re-seed combat seed and every RNG stream so hidden future outcomes
        // (monster AI rolls, random card/potion generation, future shuffles) are hidden.
        // When Runic Dome is held, current-turn stochastic enemy intents are also resampled.
        bc.seed = splitmix64(detSeed ^ 0x123456789ABCDEF0ULL);
        bc.aiRng = Random(splitmix64(detSeed ^ 0x9E3779B97F4A7C15ULL));
        bc.cardRandomRng = Random(splitmix64(detSeed ^ 0xBF58476D1CE4E5B9ULL));
        bc.miscRng = Random(splitmix64(detSeed ^ 0x94D049BB133111EBULL));
        bc.monsterHpRng = Random(splitmix64(detSeed ^ 0x2545F4914F6CDD1DULL));
        bc.potionRng = Random(splitmix64(detSeed ^ 0xD1B54A32D192ED03ULL));
        bc.shuffleRng = Random(splitmix64(detSeed ^ 0xA24BAED4963EE407ULL));

        if (!bc.player.hasRelic<RelicId::FROZEN_EYE>()) {
            // Canonicalize drawPile order before shuffling so the original secret draw order
            // cannot influence the determinized permutation.
            std::sort(
                bc.cards.drawPile.begin(),
                bc.cards.drawPile.end(),
                [](const CardInstance &a, const CardInstance &b) {
                    return std::make_tuple(
                               static_cast<int>(a.id),
                               a.upgraded,
                               a.cost,
                               a.costForTurn,
                               a.specialData,
                               a.freeToPlayOnce,
                               a.retain,
                               a.uniqueId)
                        < std::make_tuple(
                              static_cast<int>(b.id),
                              b.upgraded,
                              b.cost,
                              b.costForTurn,
                              b.specialData,
                              b.freeToPlayOnce,
                              b.retain,
                              b.uniqueId);
                });
            java::Collections::shuffle(
                bc.cards.drawPile.begin(),
                bc.cards.drawPile.end(),
                java::Random(splitmix64(detSeed ^ 0x517CC1B727220A95ULL)));
        }

        if (bc.player.hasRelic<RelicId::RUNIC_DOME>()) {
            rerollHiddenMonsterMoves(bc);
        }

        return bc;
    }

    FairSearchResult fairSearchDecision(
        const BattleContext &bc,
        const FairSearchConfig &cfg,
        std::uint64_t decisionSeed) {
        FairSearchResult result;
        if (bc.outcome != Outcome::UNDECIDED) {
            return result;
        }

        BattleScumSearcher2 proto(bc);
        BattleScumSearcher2::Node rootProto;
        proto.enumerateActionsForNode(rootProto, bc);
        if (rootProto.edges.empty()) {
            return result;
        }

        result.actionStats.reserve(rootProto.edges.size());
        for (const auto &edge : rootProto.edges) {
            result.actionStats.push_back({edge.action, 0, 0.0});
        }
        if (rootProto.edges.size() == 1) {
            return result;
        }

        const bool drawSelect = isDrawPileSelectState(bc);
        std::unordered_map<std::int16_t, std::size_t> uidToOrigIdx;
        std::unordered_map<std::uint32_t, std::size_t> bitsToOrigIdx;
        if (drawSelect) {
            uidToOrigIdx.reserve(rootProto.edges.size());
            for (std::size_t i = 0; i < rootProto.edges.size(); ++i) {
                const int selIdx = rootProto.edges[i].action.getSelectIdx();
                uidToOrigIdx.emplace(bc.cards.drawPile[selIdx].uniqueId, i);
            }
        } else {
            bitsToOrigIdx.reserve(rootProto.edges.size());
            for (std::size_t i = 0; i < rootProto.edges.size(); ++i) {
                bitsToOrigIdx.emplace(rootProto.edges[i].action.bits, i);
            }
        }

        const int simBudget = std::max(
            1,
            isBossEncounter(bc.encounter)
                ? static_cast<int>(cfg.totalSims * cfg.bossSimMultiplier)
                : cfg.totalSims);
        const int numDets = cfg.fair
            ? std::max(1, std::min(cfg.numDeterminizations, simBudget))
            : 1;

        const EvalFnc evalFnc = makeTerminalEvalFnc(cfg.pricing);

        for (int d = 0; d < numDets; ++d) {
            const int simsD = simBudget / numDets + (d < (simBudget % numDets) ? 1 : 0);
            const std::uint64_t detSeed =
                splitmix64(decisionSeed + static_cast<std::uint64_t>(d) * 0x9E3779B97F4A7C15ULL);
            const BattleContext detBc = cfg.fair ? determinizeBattleContext(bc, detSeed) : bc;

            BattleScumSearcher2 searcher(detBc, evalFnc);
            searcher.useNormalizedUct = true;
            searcher.explorationParameter = std::sqrt(2.0);
            searcher.search(simsD);
            result.simsUsed += searcher.root.simulationCount;

            for (const auto &edge : searcher.root.edges) {
                std::size_t origIdx = 0;
                bool found = false;
                if (drawSelect) {
                    const int selIdx = edge.action.getSelectIdx();
                    if (selIdx >= 0 && selIdx < static_cast<int>(detBc.cards.drawPile.size())) {
                        const auto it = uidToOrigIdx.find(detBc.cards.drawPile[selIdx].uniqueId);
                        if (it != uidToOrigIdx.end()) {
                            origIdx = it->second;
                            found = true;
                        }
                    }
                } else {
                    const auto it = bitsToOrigIdx.find(edge.action.bits);
                    if (it != bitsToOrigIdx.end()) {
                        origIdx = it->second;
                        found = true;
                    }
                }
                if (found) {
                    result.actionStats[origIdx].totalVisits += edge.node.simulationCount;
                    result.actionStats[origIdx].evalSum += edge.node.evaluationSum;
                }
            }
        }

        std::stable_sort(
            result.actionStats.begin(),
            result.actionStats.end(),
            [&](const FairActionStat &a, const FairActionStat &b) {
                if (cfg.aggregation == FairAggregation::POOLED_MEAN) {
                    const bool aVisited = a.totalVisits > 0;
                    const bool bVisited = b.totalVisits > 0;
                    if (aVisited != bVisited) {
                        return aVisited;
                    }
                    if (a.meanEval() != b.meanEval()) {
                        return a.meanEval() > b.meanEval();
                    }
                    return a.totalVisits > b.totalVisits;
                }
                if (a.totalVisits != b.totalVisits) {
                    return a.totalVisits > b.totalVisits;
                }
                return a.meanEval() > b.meanEval();
            });

        return result;
    }

    Action fairSearchRecommend(const BattleContext &bc, const FairSearchConfig &cfg) {
        const auto res = fairSearchDecision(bc, cfg, cfg.searchSeed);
        if (res.actionStats.empty()) {
            return Action(ActionType::END_TURN);
        }
        return res.actionStats.front().action;
    }

    FairPlayoutResult playoutBattleFair(
        BattleContext &bc,
        const FairSearchConfig &cfg,
        int maxDecisions) {
        FairPlayoutResult out;
        while (bc.outcome == Outcome::UNDECIDED && out.decisions < maxDecisions) {
            const std::uint64_t stepSeed =
                splitmix64(cfg.searchSeed + static_cast<std::uint64_t>(out.decisions) * 0xBF58476D1CE4E5B9ULL);
            const auto decision = fairSearchDecision(bc, cfg, stepSeed);
            if (decision.actionStats.empty()) {
                out.timedOut = true;
                return out;
            }
            ++out.decisions;
            if (decision.actionStats.size() > 1) {
                ++out.nontrivialDecisions;
            }
            out.simsTotal += decision.simsUsed;
            decision.actionStats.front().action.execute(bc);
        }
        if (bc.outcome == Outcome::UNDECIDED) {
            out.timedOut = true;
        }
        return out;
    }

}  // namespace sts::search
