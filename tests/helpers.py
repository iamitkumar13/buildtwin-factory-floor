import os

ROOT = os.path.normpath(os.path.join(os.path.dirname(
    os.path.abspath(__file__)), ".."))
DATASET = os.path.join(ROOT, "data", "bt_eval_dataset_panels.json")

from src.part1.models import Embed, Opening, Panel  # noqa: E402


def make_panel(uid="P1", width=3000.0, height=2600.0, thickness=200.0,
               grade="C30/37", openings=(), embeds=(), name="Wall Panel X"):
    return Panel(uid=uid, source_id=uid, name=name, width=width,
                 height=height, thickness=thickness, concrete_grade=grade,
                 openings=[Opening(id=f"{uid}-O{i+1}", type="window", **o)
                           for i, o in enumerate(openings)],
                 embeds=[Embed(id=f"{uid}-E{i+1}", type=e.pop("type",
                               "lifting_anchor"), **e)
                         for i, e in enumerate(embeds)])
