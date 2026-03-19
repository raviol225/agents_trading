from config import Settings
from models.analysis import AgentResult, AgentVote, AggregatedAnalysis
from datetime import datetime, timezone

# Weight per agent — ChartVision highest because it sees the full picture
AGENT_WEIGHTS: dict[str, float] = {
    "DataAnalysis":        0.15,
    "ChartVision":         0.25,
    "MarketStructure":     0.20,
    "MomentumVolatility":  0.18,
    "MacroContext":        0.12,
    # RiskManagement not included — it acts post-aggregation
}


class MLAggregatorAgent:
    """Pure Python weighted voting — no Claude API call."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def aggregate(
        self,
        symbol: str,
        timeframe: str,
        results: list[AgentResult],
    ) -> AggregatedAnalysis:
        scores: dict[str, float] = {"BUY": 0.0, "SELL": 0.0, "NO_TRADE": 0.0}
        vote_counts: dict[str, int] = {"BUY": 0, "SELL": 0, "NO_TRADE": 0}
        total_weight = 0.0

        # Skip chart vision if it had no image (confidence=0, vote=NO_TRADE)
        effective_results = []
        for r in results:
            if r.agent_name == "ChartVision" and r.confidence == 0.0:
                # Redistribute vision weight proportionally to others
                effective_results.append(r)
                continue
            effective_results.append(r)

        # Recalculate weights excluding vision-disabled
        active_weights: dict[str, float] = {}
        has_vision = any(
            r.agent_name == "ChartVision" and r.confidence > 0 for r in results
        )
        if not has_vision:
            # Redistribute vision weight to remaining agents
            redistrib = AGENT_WEIGHTS["ChartVision"] / (len(AGENT_WEIGHTS) - 1)
            for name, w in AGENT_WEIGHTS.items():
                if name != "ChartVision":
                    active_weights[name] = w + redistrib
        else:
            active_weights = dict(AGENT_WEIGHTS)

        for r in results:
            w = active_weights.get(r.agent_name, 0.1)
            weighted_vote = w * r.confidence
            scores[r.vote.value] += weighted_vote
            vote_counts[r.vote.value] += 1
            total_weight += w

        # Normalize scores
        if total_weight > 0:
            scores = {k: v / total_weight for k, v in scores.items()}

        # Determine winner
        winner_key = max(scores, key=scores.get)
        final_vote = AgentVote(winner_key)

        # Consensus check
        dominant_count = vote_counts[winner_key]
        consensus_reached = dominant_count >= self._settings.min_agent_consensus

        # If winner is BUY/SELL but confidence too low → NO_TRADE
        if final_vote != AgentVote.NO_TRADE:
            if scores[winner_key] < self._settings.min_weighted_confidence:
                final_vote = AgentVote.NO_TRADE
                reasoning = (
                    f"Weighted confidence {scores[winner_key]:.2f} below "
                    f"threshold {self._settings.min_weighted_confidence}. NO_TRADE."
                )
            elif not consensus_reached:
                final_vote = AgentVote.NO_TRADE
                reasoning = (
                    f"Only {dominant_count}/{len(results)} agents agree. "
                    f"Minimum consensus {self._settings.min_agent_consensus} not reached. NO_TRADE."
                )
            else:
                reasoning = (
                    f"{winner_key} wins with weighted score {scores[winner_key]:.2f}. "
                    f"Agent votes: BUY={vote_counts['BUY']} SELL={vote_counts['SELL']} "
                    f"NO_TRADE={vote_counts['NO_TRADE']}."
                )
        else:
            reasoning = (
                f"NO_TRADE dominant. Scores — BUY:{scores['BUY']:.2f} "
                f"SELL:{scores['SELL']:.2f} NO_TRADE:{scores['NO_TRADE']:.2f}."
            )

        return AggregatedAnalysis(
            symbol=symbol,
            timeframe=timeframe,
            timestamp=datetime.now(timezone.utc),
            agent_results=results,
            vote_summary=vote_counts,
            weighted_confidence=scores[winner_key],
            consensus_reached=consensus_reached,
            final_vote=final_vote,
            aggregation_reasoning=reasoning,
        )
