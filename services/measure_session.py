"""Measure how low the consumer group session timeout can go.

For each (heartbeat, session timeout) pair this script:
  1. sets them as group configs on a fresh group (the broker bounds them by
     group.consumer.min.* in docker-compose.yml);
  2. starts three consumers in that group, using the consumer protocol
     (KIP-848), each sleeping 40 ms per message while a producer keeps
     the topic busy;
  3. counts partitions revoked or lost during a quiet period (false deaths);
  4. kills one consumer without warning and measures how long it takes
     until another consumer is given its partitions.

    python services/measure_session.py 250:1000 500:2000 1000:3000
"""

import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid

from confluent_kafka import Consumer, Producer
from confluent_kafka.admin import AdminClient, AlterConfigOpType, ConfigEntry, ConfigResource, ResourceType

BOOTSTRAP = "127.0.0.1:9094"
TOPIC = "orders"
QUIET_SECONDS = 45
KILL_WAIT_SECONDS = 30
DELAY_PER_MESSAGE = 0.04


def worker(group):
    """One consumer. Prints one JSON line per assignment change."""

    def say(event, partitions):
        print(json.dumps({"t": time.time(), "event": event, "p": sorted(p.partition for p in partitions)}), flush=True)

    print(json.dumps({"pid": os.getpid()}), flush=True)
    c = Consumer({"bootstrap.servers": BOOTSTRAP, "group.id": group, "group.protocol": "consumer",
                  "auto.offset.reset": "latest"})
    c.subscribe([TOPIC], on_assign=lambda _, ps: say("assign", ps),
                on_revoke=lambda _, ps: say("revoke", ps), on_lost=lambda _, ps: say("lost", ps))
    while True:
        msg = c.poll(0.1)
        if msg is not None and not msg.error():
            time.sleep(DELAY_PER_MESSAGE)


def set_group_timeouts(group, heartbeat, session):
    admin = AdminClient({"bootstrap.servers": BOOTSTRAP})
    resource = ConfigResource(ResourceType.GROUP, group, incremental_configs=[
        ConfigEntry("consumer.session.timeout.ms", str(session), incremental_operation=AlterConfigOpType.SET),
        ConfigEntry("consumer.heartbeat.interval.ms", str(heartbeat), incremental_operation=AlterConfigOpType.SET),
    ])
    admin.incremental_alter_configs([resource])[resource].result()


def keep_producing(stop):
    p = Producer({"bootstrap.servers": BOOTSTRAP, "linger.ms": 5})
    n = 0
    while not stop.is_set():
        p.produce(TOPIC, key=f"cliente-{n % 50}", value=b"{}")
        p.poll(0)
        n += 1
        time.sleep(0.02)  # about 50 messages per second, more than three consumers keep up with
    p.flush(5)


def read_events(proc, name, events, lock, pids):
    for line in proc.stdout:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if "pid" in e:
            pids[name] = e["pid"]
            continue
        with lock:
            events.append((e["t"], name, e["event"], e["p"]))


def trial(heartbeat, session):
    group = f"measure-{heartbeat}-{session}-{uuid.uuid4().hex[:6]}"
    set_group_timeouts(group, heartbeat, session)
    events, lock = [], threading.Lock()
    procs, pids = {}, {}
    for name in ("a", "b", "c"):
        proc = subprocess.Popen([sys.executable, __file__, "--worker", group], stdout=subprocess.PIPE, text=True)
        procs[name] = proc
        threading.Thread(target=read_events, args=(proc, name, events, lock, pids), daemon=True).start()

    def owners():
        owned = {}
        with lock:
            for _, name, event, parts in events:
                for p in parts:
                    if event == "assign":
                        owned[p] = name
                    elif owned.get(p) == name:
                        del owned[p]
        return owned

    deadline = time.time() + 60
    while len(owners()) < 3 or len(set(owners().values())) < 3:
        if time.time() > deadline:
            return {"heartbeat": heartbeat, "session": session, "error": "group never settled"}
        time.sleep(0.2)

    quiet_start = time.time()
    time.sleep(QUIET_SECONDS)
    with lock:
        false_deaths = sum(1 for t, _, ev, _ in events if t >= quiet_start and ev in ("revoke", "lost"))

    victim = owners()
    victim_name = next(iter(sorted(set(victim.values()))))
    victim_parts = sorted(p for p, n in victim.items() if n == victim_name)
    killed_at = time.time()
    # The venv python.exe on Windows is a launcher with the real interpreter
    # as a child, so kill the pid the worker reported, not the launcher.
    os.kill(pids[victim_name], signal.SIGTERM)

    taken_at = None
    while time.time() < killed_at + KILL_WAIT_SECONDS:
        with lock:
            hits = [t for t, n, ev, ps in events if t >= killed_at and n != victim_name and ev == "assign"
                    and set(ps) & set(victim_parts)]
        if hits:
            taken_at = min(hits)
            break
        time.sleep(0.05)

    for name, proc in procs.items():
        if name != victim_name:
            os.kill(pids[name], signal.SIGTERM)
        proc.kill()
    return {
        "heartbeat": heartbeat,
        "session": session,
        "false_deaths_in_quiet_period": false_deaths,
        "reassigned_after_s": round(taken_at - killed_at, 2) if taken_at else None,
    }


def main(pairs):
    stop = threading.Event()
    threading.Thread(target=keep_producing, args=(stop,), daemon=True).start()
    try:
        for pair in pairs:
            heartbeat, session = (int(x) for x in pair.split(":"))
            print(json.dumps(trial(heartbeat, session)), flush=True)
    finally:
        stop.set()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(sys.argv[2])
    else:
        main(sys.argv[1:])
