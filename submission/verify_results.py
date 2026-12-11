"""Tính lại số đo từ log và kiểm các ngưỡng chính của bài Day 25.

Chạy từ thư mục gốc: python3 submission/verify_results.py
Script chỉ đọc results/, không thay đổi kết quả đo.
"""
import csv
import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
R = ROOT / "results"


def read(name):
    return json.loads((R / name).read_text())


def main():
    baseline = read("baseline.json")
    logs = [json.loads(line) for line in (R / "baseline.requests.jsonl").read_text().splitlines()]
    ok = [r for r in logs if r["status"] == 200]
    samples = sorted(r["ttft_ms"] for r in ok)
    p95 = samples[min(len(samples) - 1, int(0.95 * len(samples))) ]
    assert p95 == baseline["ttft_ms"]["p95"]
    assert round(len(ok) / len(logs), 4) == baseline["success_rate"]
    assert baseline["meets_slo"]
    print(f"Baseline: {len(logs)} requests; p95 tự tính = {p95} ms; khớp summary.")
    mean_total = sum(r["total_ms"] for r in ok) / len(ok) / 1000
    print(f"Thời gian lưu trung bình baseline: {mean_total:.4f} s; 6/W = {6/mean_total:.2f} req/s.")
    chaos = read("chaos.json")["scenarios"]
    for name, minimum in (("errors", .97), ("outage", .95)):
        s = chaos[name]
        assert s["success_rate"] >= minimum
        assert s["amplification"] <= 1.6
    fairness = read("fairness.json")
    assert fairness["shop"]["good_rate"] >= .9
    rows = list(csv.DictReader((R / "ramp.csv").open()))
    last = next(r for r in rows if float(r["offered_rps"]) == 28)
    maximum = read("ramp_meta.json")["max_goodput_rps"]
    ratio = float(last["goodput_rps"]) / maximum
    assert ratio >= .8
    print(f"Goodput ở 28 req/s / goodput lớn nhất = {ratio:.2%}.")
    print(f"Replica provider tối thiểu theo peak đo được: ceil(60/{maximum}) = {math.ceil(60/maximum)}.")
    summary = read("alerts.json")["summary"]
    assert summary == {"fast_burn_paged": True, "slow_burn_paged": True,
                       "chronic_ticketed": True, "chronic_paged": False,
                       "blip_paged": False, "noise_pages": 0}
    policy_hash = hashlib.sha256((ROOT / "submission/policy.py").read_bytes()).hexdigest()
    for name in ("baseline.json", "chaos.json", "fairness.json", "ramp_meta.json"):
        assert read(name)["meta"]["policy_sha256"] == policy_hash
    print("Đạt các ngưỡng đo lường A–E; kết quả khớp policy hiện tại.")


if __name__ == "__main__":
    main()
