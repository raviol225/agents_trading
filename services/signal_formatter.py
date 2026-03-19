from models.signal import TradingSignal
from models.analysis import AgentVote


EMOJI = {
    AgentVote.BUY: "🟢",
    AgentVote.SELL: "🔴",
    AgentVote.NO_TRADE: "⚪",
}


class SignalFormatter:

    @staticmethod
    def to_html(signal: TradingSignal) -> str:
        e = EMOJI.get(signal.action, "⚪")
        is_pre_session = getattr(signal, "analysis_mode", "live") == "pre_session"

        # Header — differentiate pre-session outlook from live trade signals
        if is_pre_session:
            lines = [
                f"<b>🔭 PRE-SESSION OUTLOOK: {signal.action} {signal.symbol} ({signal.timeframe})</b>",
                f"<i>⚠️ Market closed — directional forecast for next open</i>",
                f"<code>{'─' * 32}</code>",
            ]
        else:
            lines = [
                f"<b>{e} SIGNAL: {signal.action} {signal.symbol} ({signal.timeframe})</b>",
                f"<code>{'─' * 32}</code>",
            ]

        if signal.action != AgentVote.NO_TRADE and not is_pre_session:
            lines += [
                f"Entry:     <code>{signal.entry_price:,.6g}</code>",
                f"Stop Loss: <code>{signal.stop_loss:,.6g}</code>",
                f"TP1:       <code>{signal.take_profit_1:,.6g}</code>",
                f"TP2:       <code>{signal.take_profit_2:,.6g}</code>",
                f"Size:      <code>{signal.position_size_pct:.2f}%</code>  "
                f"R:R <code>{signal.risk_reward_ratio:.1f}x</code>",
            ]
        elif signal.action != AgentVote.NO_TRADE and is_pre_session:
            # For pre-session: show indicative levels but mark them as reference only
            lines += [
                f"Direction: <b>{signal.action}</b> at open",
                f"Ref. Entry: <code>{signal.entry_price:,.6g}</code>",
                f"Ref. SL:    <code>{signal.stop_loss:,.6g}</code>",
                f"Ref. TP1:   <code>{signal.take_profit_1:,.6g}</code>",
                f"<i>(Indicative — confirm at market open)</i>",
            ]

        lines += [
            f"Confidence: <code>{signal.confidence * 100:.0f}%</code>",
            f"<code>{'─' * 32}</code>",
        ]

        # Decision agent synthesis (the key addition — rich narrative)
        synthesis = signal.analysis.decision_synthesis
        if synthesis:
            short_synthesis = synthesis[:400].replace("<", "&lt;").replace(">", "&gt;")
            lines.append(f"🧠 <b>Analysis:</b> <i>{short_synthesis}</i>")
            lines.append(f"<code>{'─' * 32}</code>")

        # Agent vote summary (excluding DecisionAgent from counts)
        specialist_results = [
            r for r in signal.analysis.agent_results if r.agent_name != "DecisionAgent"
        ]
        vs = signal.analysis.vote_summary
        lines.append(
            f"Agents: "
            f"🟢 BUY {vs.get('BUY', 0)} | "
            f"🔴 SELL {vs.get('SELL', 0)} | "
            f"⚪ NO_TRADE {vs.get('NO_TRADE', 0)}"
        )

        # Top specialist reasoning
        top = max(
            (r for r in specialist_results if r.vote != AgentVote.NO_TRADE),
            key=lambda r: r.confidence,
            default=None,
        )
        if top:
            short_reason = top.reasoning[:180].replace("<", "&lt;").replace(">", "&gt;")
            lines.append(f"<i>{top.agent_name}: {short_reason}</i>")

        if signal.risk_warnings:
            lines.append(f"⚠️ {' | '.join(signal.risk_warnings)}")

        lines.append(f"\n<code>ID: {signal.signal_id[:8]}</code>")

        return "\n".join(lines)

    @staticmethod
    def to_text(signal: TradingSignal) -> str:
        """Plain text version for non-HTML contexts."""
        lines = [
            f"SIGNAL: {signal.action} {signal.symbol} ({signal.timeframe})",
            f"{'=' * 36}",
        ]
        if signal.action != AgentVote.NO_TRADE:
            lines += [
                f"Entry:      {signal.entry_price}",
                f"Stop Loss:  {signal.stop_loss}",
                f"TP1:        {signal.take_profit_1}",
                f"TP2:        {signal.take_profit_2}",
                f"Size:       {signal.position_size_pct:.2f}%",
                f"R:R:        {signal.risk_reward_ratio:.1f}x",
            ]
        lines.append(f"Confidence: {signal.confidence * 100:.0f}%")
        vs = signal.analysis.vote_summary
        lines.append(f"Votes: BUY={vs.get('BUY',0)} SELL={vs.get('SELL',0)} NO_TRADE={vs.get('NO_TRADE',0)}")
        return "\n".join(lines)
