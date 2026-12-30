"""Generate the timing table from raw QPC measurements, without trimming outliers."""

from statistics import median
import json
from pathlib import Path
from math import ceil


def read(name):
    return [
        json.loads(line)
        for line in (Path(__file__).resolve().parents[1] / "build" / f"{name}.jsonl")
        .read_text()
        .splitlines()
    ]


def describe(values):
    return f"{median(values):.1f} / {sorted(values)[ceil(len(values) * 0.95) - 1]:.1f} / {max(values):.1f}"


def summarize(label, group, budget):
    assert group
    print(
        "|",
        label,
        len(group),
        "|",
        " | ".join(
            describe([r[k] for r in group])
            for k in ("visible", "firstContent", "input", "ready", "complete")
        ),
        "|",
        sum(x["firstContent"] > 500 for x in group),
        "|",
        sum(x["complete"] > budget for x in group),
        "|",
    )


if __name__ == "__main__":
    data = read("validation")
    for cold in (True, False):
        group = [r for r in data if r["cold"] == cold]
        summarize("空缓存" if cold else "复用", group, 3000 if cold else 1000)
        print(
            "exceeded",
            [
                (i + 1, r["complete"])
                for i, r in enumerate(group)
                if r["complete"] > (3000 if cold else 1000)
            ],
        )
        print("WebView window", describe([x["window"] for x in group]))
    print(data[-1])
    if (Path(__file__).resolve().parents[1] / "build/afterExport.jsonl").exists():
        summarize("导出后", read("afterExport"), 1000)
