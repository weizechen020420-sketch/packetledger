"""A deterministic fault schedule. All values are synthetic."""
from random import Random

EPOCH = 1790812800000


def generate(seed=42):
    """Yield receipt records ordered by gateway time, without using a clock."""
    rng = Random(seed)
    queue = []
    profiles = [
        ("ESS-01", "A", 45, 0), ("ESS-01", "B", 50, 60),
        ("ESS-02", "A", 54, 0), ("ESS-03", "A", 54, 0),
        ("ESS-04", "A", 56, 0),
    ]
    for device, boot, size, offset in profiles:
        for seq in range(1, size + 1):
            send = EPOCH + (offset + seq) * 1000
            delay = rng.randint(15, 120)
            mv = 24200 + rng.randint(-150, 150)
            ma = 3400 + rng.randint(-350, 350)
            temp = 280 + rng.randint(-20, 20)
            if device == "ESS-01" and boot == "A":
                if 11 <= seq <= 20:  # arrive in reverse order just before 37
                    delay = (36 - seq) * 1000 + 200 + (20 - seq) * 60
                if seq == 14:
                    ma = 8250
                if seq == 33:
                    temp = 610
            if device == "ESS-02" and seq in (7, 39):
                continue
            if device == "ESS-03" and seq % 8 == 0:
                delay += 2500
            if device == "ESS-04" and seq == 24:
                delay += 18000
            event = dict(device=device, boot=boot, seq=seq, sent_ms=send,
                         recv_ms=send + delay, mv=mv, ma=ma, temp_dc=temp)
            queue.append(event)
            if device == "ESS-01" and boot == "A" and seq in (43, 44):
                queue.append(dict(event, recv_ms=EPOCH + 45200 + (seq - 43) * 100))
            if device == "ESS-01" and boot == "B" and seq == 27:
                queue.append(dict(event, recv_ms=send + 500, mv=mv + 200))
    for i, event in enumerate(sorted(queue, key=lambda e: e["recv_ms"]), 1):
        yield dict(receipt=f"R{i:04d}", **event)


def inject(events, device, boot, seq, fault, delay_ms=15000):
    """Perturb one unambiguous transmission. A new trace requires a fresh DB."""
    rows = list(events)
    targets = [e for e in rows if (e["device"], e["boot"], e["seq"]) == (device, boot, seq)]
    if len(targets) != 1:
        raise ValueError("select exactly one transmission (no existing duplicate or conflict)")
    target = targets[0]
    if not 0 <= delay_ms <= 86400000:
        raise ValueError("delay must be between 0 and 86400000 ms")
    if fault == "drop":
        rows.remove(target)
    elif fault == "delay":
        rows[rows.index(target)] = dict(target, recv_ms=target["recv_ms"] + delay_ms)
    elif fault in ("duplicate", "conflict"):
        receipt = "fault-1"
        ids = {e["receipt"] for e in rows}
        for i in range(1, len(ids) + 2):
            receipt = f"fault-{i}"
            if receipt not in ids:
                break
        extra = dict(target, receipt=receipt, recv_ms=target["recv_ms"] + delay_ms)
        if fault == "conflict":
            extra["mv"] ^= 1
        rows.append(extra)
    else:
        raise ValueError("unknown fault")
    if not rows:
        raise ValueError("fault removed the only transmission")
    return sorted(rows, key=lambda e: e["recv_ms"])
