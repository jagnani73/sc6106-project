"""scripts/deploy.py logic that needs no network: resuming a broadcast and checking creation code.
Nothing here signs a real transaction or sends one."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("deploy_script", ROOT / "scripts" / "deploy.py")
deploy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(deploy)

METADATA = "a2646970667358" + "11" * 41 + "0033"  # CBOR-like tail; 0x0033 = 51 bytes before the length field
ARTS = {name: {"bytecode": "0x6080" + f"{i:02x}" * 4 + METADATA} for i, name in enumerate(deploy.NAMES)}
IDENTITY = deploy.progress_identity(deploy.SEPOLIA, "0xDeployer", "0xTreasury", ARTS)


def signed(label, nonce=0):
    return {"hash": f"0x{label}", "nonce": nonce, "raw": f"0xraw-{label}"}


class FakeNode:
    """Records the order of signs, saves, broadcasts and waits; every transaction succeeds."""

    def __init__(self):
        self.log = []
        self.saved = []

    def sign(self, label, builder):
        self.log.append(("sign", label, builder))
        return signed(label)

    def broadcast(self, label, tx):
        self.log.append(("broadcast", label, tx["hash"]))

    def wait(self, label, tx):
        self.log.append(("wait", label, tx["hash"]))
        return {"status": 1, "blockNumber": 1, "gasUsed": 21000, "contractAddress": f"addr-{label}"}

    def save(self, transactions):
        self.log.append(("save", sorted(transactions)))
        self.saved.append(json.loads(json.dumps(transactions)))

    def run(self, transactions):
        return deploy.run_steps(steps(), transactions, self.sign, self.broadcast, self.wait, self.save)


def steps():
    """Each builder names the earlier addresses it uses, so the test can check what a resumed step saw."""
    return (
        ("TestSGD", lambda r: "build TestSGD"),
        ("InvoiceRegistry", lambda r: "build InvoiceRegistry"),
        ("InvoiceMarket", lambda r: f"build InvoiceMarket({r['InvoiceRegistry']['contractAddress']}, "
                                    f"{r['TestSGD']['contractAddress']})"),
        ("setMarket", lambda r: f"setMarket({r['InvoiceMarket']['contractAddress']})"),
    )


def test_fresh_run_saves_each_signed_transaction_before_sending_it():
    node = FakeNode()
    receipts = node.run({})
    assert list(receipts) == list(deploy.STEPS)
    expected, done = [], []
    for label in deploy.STEPS:
        done.append(label)
        expected += [("sign", label), ("save", sorted(done)), ("broadcast", label), ("wait", label)]
    assert [e[:2] for e in node.log] == expected
    assert node.saved[-1] == {label: signed(label) for label in deploy.STEPS}


def test_resume_waits_for_recorded_steps_and_signs_only_the_rest():
    node = FakeNode()
    recorded = {"TestSGD": signed("old-token", 7), "InvoiceRegistry": signed("old-registry", 8)}
    receipts = node.run(json.loads(json.dumps(recorded)))

    assert [e[1] for e in node.log if e[0] == "sign"] == ["InvoiceMarket", "setMarket"]
    assert [e[1] for e in node.log if e[0] == "broadcast"] == ["InvoiceMarket", "setMarket"]  # never re-signed
    assert ("wait", "TestSGD", "0xold-token") in node.log
    assert ("wait", "InvoiceRegistry", "0xold-registry") in node.log
    # The resumed market deployment uses the addresses from the recorded receipts.
    assert ("sign", "InvoiceMarket", "build InvoiceMarket(addr-InvoiceRegistry, addr-TestSGD)") in node.log
    assert node.saved[-1] == {**recorded, "InvoiceMarket": signed("InvoiceMarket"), "setMarket": signed("setMarket")}
    assert list(receipts) == list(deploy.STEPS)


def test_a_reverted_step_stops_the_run_and_only_that_step_is_signed_again():
    node = FakeNode()
    ok = node.wait
    node.wait = lambda label, tx: ({"status": 0, "blockNumber": 1, "gasUsed": 1, "contractAddress": None}
                                   if label == "setMarket" else ok(label, tx))
    with pytest.raises(SystemExit):
        node.run({})
    recorded = node.saved[-1]
    # The reverted transaction stays on record (its nonce is used) under a key that is not a step name.
    assert recorded["setMarket reverted 0xsetMarket"] == signed("setMarket")
    assert "setMarket" not in recorded and {"TestSGD", "InvoiceRegistry", "InvoiceMarket"} <= recorded.keys()

    rerun = FakeNode()
    rerun.run(recorded)
    assert [entry[1] for entry in rerun.log if entry[0] == "sign"] == ["setMarket"]
    assert deploy.next_nonce(0, {"setMarket reverted 0x1": signed("x", 7)}) == 8


def test_a_failed_send_leaves_the_signed_transaction_recorded():
    """If sending raises (for example a timeout after the node accepted it), the next run must not sign a new
    transaction for that step: it finds the record and waits for (or re-sends) the same bytes."""
    node = FakeNode()

    def broken(label, tx):
        raise TimeoutError("read timed out")

    node.broadcast = broken
    with pytest.raises(TimeoutError):
        node.run({})
    assert node.saved == [{"TestSGD": signed("TestSGD")}]


def test_new_nonces_follow_every_recorded_step():
    recorded = {"TestSGD": signed("a", 4), "InvoiceRegistry": signed("b", 5)}
    assert deploy.next_nonce(5, recorded) == 6  # a lagging node still counts only up to nonce 4
    assert deploy.next_nonce(9, recorded) == 9
    assert deploy.next_nonce(3, {}) == 3


def test_progress_round_trip_and_refusals(tmp_path):
    path = tmp_path / "sepolia.progress.json"
    assert deploy.load_progress(path, IDENTITY) == {}
    deploy.save_progress(path, IDENTITY, {"TestSGD": signed("a")})
    assert deploy.load_progress(path, IDENTITY) == {"TestSGD": signed("a")}
    assert [p.name for p in tmp_path.iterdir()] == [path.name]  # the temporary file was renamed

    other_build = {**ARTS, "InvoiceRegistry": {"bytecode": "0x6080ffff" + METADATA}}
    for identity in (deploy.progress_identity(deploy.SEPOLIA, "0xSomeoneElse", "0xTreasury", ARTS),
                     deploy.progress_identity(deploy.SEPOLIA, "0xDeployer", "0xTreasury", other_build)):
        with pytest.raises(SystemExit):
            deploy.load_progress(path, identity)

    deploy.save_progress(path, IDENTITY, {"TestSGD": {"hash": "0xa"}})  # no nonce or signed bytes
    with pytest.raises(SystemExit):
        deploy.load_progress(path, IDENTITY)


class FakeEth:
    def __init__(self, inputs):
        self.inputs = inputs

    def get_transaction(self, tx_hash):
        return {"input": self.inputs[tx_hash]}


class FakeW3:
    def __init__(self, inputs):
        self.eth = FakeEth(inputs)


def test_creation_code_must_match_the_build_apart_from_metadata():
    constructor_args = "00" * 32
    remix_metadata = "a2646970667358" + "22" * 41 + "0033"  # same source, other file names: other hash
    code = {name: ARTS[name]["bytecode"][2:-len(METADATA)] for name in deploy.NAMES}
    inputs = {
        "0xTestSGD": bytes.fromhex(ARTS["TestSGD"]["bytecode"][2:] + constructor_args),
        "0xInvoiceRegistry": bytes.fromhex(code["InvoiceRegistry"] + remix_metadata + constructor_args),
        "0xInvoiceMarket": bytes.fromhex("6080dead" + METADATA + constructor_args),  # built from other source
    }
    receipts = {name: {"transactionHash": f"0x{name}"} for name in deploy.NAMES}
    assert deploy.creation_code_matches(FakeW3(inputs), ARTS, receipts) == {
        "TestSGD": True, "InvoiceRegistry": True, "InvoiceMarket": False}
