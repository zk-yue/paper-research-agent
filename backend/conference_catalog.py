"""Supported conference series and their public names."""

from typing import Literal

Venue = Literal["CoRL", "RSS", "ICRA", "IROS", "CVPR", "ICCV", "NeurIPS", "ICML", "ICLR"]

NAMES = {
    "CoRL": "Conference on Robot Learning",
    "RSS": "Robotics: Science and Systems",
    "ICRA": "International Conference on Robotics and Automation",
    "IROS": "International Conference on Intelligent Robots and Systems",
    "ICML": "International Conference on Machine Learning",
    "ICLR": "International Conference on Learning Representations",
    "NeurIPS": "Conference on Neural Information Processing Systems",
    "CVPR": "Conference on Computer Vision and Pattern Recognition",
    "ICCV": "International Conference on Computer Vision",
}


def normalize_venue(value):
    text = str(value or "").strip().casefold()
    for venue, name in NAMES.items():
        if text in (venue.casefold(), name.casefold()) or (venue == "NeurIPS" and text == "nips"):
            return venue
    raise ValueError("支持的会议为 " + "、".join(NAMES))
