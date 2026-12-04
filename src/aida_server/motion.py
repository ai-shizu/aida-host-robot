"""判断モードからBB-8式動作プリミティブへの変換。"""

from __future__ import annotations

from .models import InterventionMode, MotionCommand, RobotAction


class MotionPlanner:
    """サーバー判断を、実機が解釈できる最小コマンド列に落とす。

    位置制御ではなく短いプリミティブを返す。顔の向き維持と頭の旋回は
    BB-8再現の中心なので、移動と頭 yaw を分けて出力する。
    """

    def immediate_reaction(
        self,
        mode: InterventionMode,
        target_participant_id: str | None = None,
        priority: float = 0.0,
        shared_laughter: bool = False,
    ) -> MotionCommand:
        command = self.plan(
            mode,
            target_participant_id=target_participant_id,
            priority=priority,
            shared_laughter=shared_laughter,
        )[0]
        return command.model_copy(
            update={
                "intensity": min(command.intensity, 0.35),
                "duration_ms": min(command.duration_ms, 300),
                "reason": f"発話生成を待たない先行反応: {command.reason}",
            }
        )

    @staticmethod
    def remaining_after_immediate(
        commands: list[MotionCommand],
        immediate: MotionCommand,
    ) -> list[MotionCommand]:
        if not commands:
            return []
        first = commands[0]
        same_shape = all(
            getattr(first, field) == getattr(immediate, field)
            for field in ("action", "target_participant_id", "linear_x", "linear_y", "head_yaw_rate_dps", "keep_face_direction")
        )
        if not same_shape:
            return commands
        remaining_ms = first.duration_ms - immediate.duration_ms
        remainder = list(commands[1:])
        if remaining_ms <= 0:
            return remainder
        return [first.model_copy(update={"duration_ms": remaining_ms}), *remainder]

    def plan(
        self,
        mode: InterventionMode,
        target_participant_id: str | None = None,
        priority: float = 0.0,
        shared_laughter: bool = False,
    ) -> list[MotionCommand]:
        intensity = min(1.0, max(0.2, 0.25 + priority * 0.45))
        if mode == InterventionMode.RETREAT:
            return [
                MotionCommand(
                    action=RobotAction.RETREAT,
                    intensity=0.35,
                    duration_ms=1400,
                    linear_x=-0.24,
                    linear_y=0.0,
                    keep_face_direction=True,
                    reason="盛り上がっている場から静かに退避する",
                ),
                MotionCommand(
                    action=RobotAction.DIM_FACE,
                    intensity=0.25,
                    duration_ms=500,
                    reason="介入しないことを顔の明かりで示す",
                ),
            ]
        if mode == InterventionMode.COMMON_GROUND:
            return [
                MotionCommand(
                    action=RobotAction.TURN_TO,
                    target_participant_id=target_participant_id,
                    intensity=intensity,
                    duration_ms=550,
                    head_yaw_rate_dps=55.0,
                    keep_face_direction=False,
                    reason="共通点を伝える相手へ頭を向ける",
                ),
                MotionCommand(
                    action=RobotAction.APPROACH,
                    target_participant_id=target_participant_id,
                    intensity=intensity,
                    duration_ms=800,
                    linear_x=0.18,
                    linear_y=0.0,
                    keep_face_direction=True,
                    reason="近づいて場に共有事実として差し込む",
                ),
                MotionCommand(
                    action=RobotAction.NOD, intensity=0.45, duration_ms=650, reason="共通点の提示に頷きを添える"
                ),
            ]
        if mode == InterventionMode.TOPIC_SUPPLY:
            return [
                MotionCommand(
                    action=RobotAction.APPROACH,
                    target_participant_id=target_participant_id,
                    intensity=intensity,
                    duration_ms=750,
                    linear_x=0.15,
                    linear_y=0.0,
                    keep_face_direction=True,
                    reason="話題供給の前に二人の間へ静かに入る",
                ),
                MotionCommand(action=RobotAction.NOD, intensity=0.4, duration_ms=600, reason="発話の合図になる頷き"),
            ]
        if mode == InterventionMode.LOW_PRESSURE:
            return [
                MotionCommand(
                    action=RobotAction.HOLD,
                    intensity=0.2,
                    duration_ms=900,
                    linear_x=0.0,
                    linear_y=0.0,
                    keep_face_direction=True,
                    reason="圧をかけずその場で待つ",
                )
            ]
        if mode == InterventionMode.ACKNOWLEDGE:
            action = RobotAction.JOY if shared_laughter else RobotAction.NOD
            return [
                MotionCommand(
                    action=action,
                    target_participant_id=target_participant_id,
                    intensity=intensity,
                    duration_ms=700,
                    linear_x=0.0 if shared_laughter else 0.04,
                    linear_y=0.0,
                    keep_face_direction=True,
                    reason="二人の笑いにだけ体で同調する" if shared_laughter else "会話の相槌として頷く",
                )
            ]
        if mode == InterventionMode.MESSAGE_RELAY:
            return [
                MotionCommand(
                    action=RobotAction.TURN_TO,
                    target_participant_id=target_participant_id,
                    intensity=intensity,
                    duration_ms=600,
                    head_yaw_rate_dps=60.0,
                    keep_face_direction=False,
                    reason="伝言を届ける相手へ向き直る",
                )
            ]
        return [
            MotionCommand(
                action=RobotAction.HOLD,
                intensity=0.15,
                duration_ms=500,
                linear_x=0.0,
                linear_y=0.0,
                keep_face_direction=True,
                reason="介入せず観察を続ける",
            )
        ]
