"""Three-dimensional MuJoCo simulation of the AIDA BB-8 drive."""

from .config import DEFAULT_PARAMETERS, Drive3DParameters

__all__ = ["DEFAULT_PARAMETERS", "Drive3DParameters", "Drive3DLog", "Drive3DSimulator"]


def __getattr__(name: str):
    if name in {"Drive3DLog", "Drive3DSimulator"}:
        from .runtime import Drive3DLog, Drive3DSimulator

        return {"Drive3DLog": Drive3DLog, "Drive3DSimulator": Drive3DSimulator}[name]
    raise AttributeError(name)
