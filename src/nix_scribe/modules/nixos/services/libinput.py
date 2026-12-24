from nix_scribe.lib.nix_module import NixModule, option


class LibinputMouse(NixModule):
    """Libinput mouse/pointer device configuration."""

    accelPointsFallback: list[int | float] = option()
    accelPointsMotion: list[int | float] = option()
    accelPointsScroll: list[int | float] = option()
    accelProfile: str = option(nix_default="adaptive")
    accelSpeed: str = option()
    accelStepFallback: int | float = option()
    accelStepMotion: int | float = option()
    accelStepScroll: int | float = option()
    buttonMapping: str = option()
    calibrationMatrix: str = option()
    clickMethod: str = option()
    dev: str = option()
    disableWhileTyping: bool = option(nix_default=False)
    horizontalScrolling: bool = option(nix_default=True)
    leftHanded: bool = option(nix_default=False)
    middleEmulation: bool = option(nix_default=True)
    naturalScrolling: bool = option(nix_default=False)
    scrollButton: int = option()
    scrollMethod: str = option(nix_default="twofinger")
    sendEventsMode: str = option(nix_default="enabled")
    tapping: bool = option(nix_default=True)
    tappingButtonMap: str = option()
    tappingDragLock: bool = option(nix_default=True)
    transformationMatrix: str = option()


class LibinputTouchpad(NixModule):
    """Libinput touchpad device configuration."""

    accelPointsFallback: list[int | float] = option()
    accelPointsMotion: list[int | float] = option()
    accelPointsScroll: list[int | float] = option()
    accelProfile: str = option(nix_default="adaptive")
    accelSpeed: str = option()
    accelStepFallback: int | float = option()
    accelStepMotion: int | float = option()
    accelStepScroll: int | float = option()
    buttonMapping: str = option()
    calibrationMatrix: str = option()
    clickMethod: str = option()
    dev: str = option()
    disableWhileTyping: bool = option(nix_default=False)
    horizontalScrolling: bool = option(nix_default=True)
    leftHanded: bool = option(nix_default=False)
    middleEmulation: bool = option(nix_default=True)
    naturalScrolling: bool = option(nix_default=False)
    scrollButton: int = option()
    scrollMethod: str = option(nix_default="twofinger")
    sendEventsMode: str = option(nix_default="enabled")
    tapping: bool = option(nix_default=True)
    tappingButtonMap: str = option()
    tappingDragLock: bool = option(nix_default=True)
    transformationMatrix: str = option()


class Libinput(
    NixModule,
    prefix="services.libinput",
    claims={"xf86-input-libinput"},
):
    """Libinput X11 input driver configuration."""

    enable: bool = option()
    mouse: LibinputMouse = option()
    touchpad: LibinputTouchpad = option()
