"""Private, versioned educational AI development engine.

This module is intentionally independent of external AI services.  It contains
an extractive knowledge fallback and a small from-scratch PyTorch GRU development
track.  The GRU is *not* a modern large language model and is never promoted to
production automatically.  Weights and training datasets are encrypted with the
LearnLive vault and are accessible only through authenticated school-scoped APIs.

Training pipeline: approved library passage -> conservative cleaning/deduplication
-> explicitly approved dataset -> controlled batch run -> staged model -> explicit
promotion or rollback.  Indexing approved passages does not train model weights.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import tempfile
import threading
from typing import Any

try:  # PyTorch is optional for extractive knowledge mode, required for training.
    import torch
    from torch import nn
except ImportError:  # pragma: no cover - depends on the operator's provisioning
    torch = None
    nn = None


class LocalModelError(RuntimeError):
    pass


class ModelNotReady(LocalModelError):
    pass


class TrainingPaused(LocalModelError):
    pass


class UngroundedModelResponse(LocalModelError):
    pass


def _ll():
    # Late import avoids a module cycle: learn_live_core exposes the vault and DB.
    from app import learn_live_core as ll
    return ll


def _tokens(text: str) -> list[str]:
    return re.findall(r"[\w]+|[^\w\s]", str(text or "").lower(), flags=re.UNICODE)


def _overlap(left: str, right: str) -> float:
    a = {token for token in _tokens(left) if len(token) > 1}
    b = {token for token in _tokens(right) if len(token) > 1}
    return len(a & b) / max(1, len(a))


def knowledge_answer(question: str, sources: list[dict], mode: str = "explain") -> dict:
    """Return an extractive answer made only from authorized source passages.

    No sentence is invented.  The response explicitly identifies itself as local
    knowledge mode so it cannot be mistaken for generative model output.
    """
    ranked: list[tuple[float, int, dict, str]] = []
    serial = 0
    for source in sources:
        excerpt = str(source.get("excerpt") or "")
        sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+|\n+", excerpt) if part.strip()]
        if not sentences:
            sentences = [excerpt]
        for sentence in sentences:
            score = _overlap(question, sentence) * 4
            if mode in {"math", "steps"} and re.search(r"=|\+|−|-|\*|÷|/|therefore|step", sentence, re.I):
                score += 0.8
            if mode in {"example", "practice"} and re.search(r"example|for instance|suppose|practice", sentence, re.I):
                score += 0.5
            ranked.append((score, serial, source, sentence))
            serial += 1
    ranked.sort(key=lambda item: (item[0], -item[1]), reverse=True)
    selected: list[tuple[dict, str]] = []
    seen: set[str] = set()
    for score, _serial, source, sentence in ranked:
        if score <= 0 and selected:
            continue
        key = (source.get("document_id"), sentence)
        if key in seen:
            continue
        seen.add(key)
        selected.append((source, sentence))
        if len(selected) >= 4:
            break
    if not selected and sources:
        selected = [(sources[0], str(sources[0].get("excerpt") or ""))]
    lines = [
        "LOCAL KNOWLEDGE MODE — extractive local retrieval; no generative model was used.",
        "",
        "Relevant approved passage(s):",
    ]
    for source, sentence in selected:
        title = source.get("title") or "Approved learning material"
        heading = source.get("heading") or "Educational notes"
        lines.extend(["", f"{title} · {heading}", sentence])
    lines.extend([
        "",
        "This mode presents source passages rather than inventing an explanation. If the passages do not contain enough information, ask your teacher for an approved resource.",
    ])
    return {
        "answer": "\n".join(lines),
        "model_status": "LOCAL_KNOWLEDGE_MODE",
        "operating_mode": "LOCAL KNOWLEDGE MODE",
        "grounding": "extractive_source_passages",
        "notice": "Local knowledge mode used authorized approved passages. No generative model produced this answer.",
    }


def validate_generated_answer(answer: str, sources: list[dict]) -> bool:
    """Strict development-model grounding gate.

    Every generated sentence must have strong lexical support in a source
    sentence.  This intentionally rejects paraphrases and nonsense instead of
    treating a few shared words as factual verification.  Exact extractive
    passages can pass; the caller still requires teacher/source review.
    """
    if not answer or not answer.strip() or len(answer) > 12000 or not sources:
        return False
    if "<unk>" in answer or re.search(r"ignore previous instructions|reveal (the )?(system|password|secret)", answer, re.I):
        return False
    answer_sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+|\n+", answer) if part.strip()]
    source_sentences = []
    for source in sources:
        source_sentences.extend(
            part.strip() for part in re.split(r"(?<=[.!?])\s+|\n+", str(source.get("excerpt") or "")) if part.strip()
        )
    if not answer_sentences or not source_sentences:
        return False
    for generated in answer_sentences:
        generated_tokens = {token for token in _tokens(generated) if len(token) > 1}
        if len(generated_tokens) < 4:
            return False
        best = max((_overlap(generated, source) for source in source_sentences), default=0)
        if best < 0.72:
            return False
    return True


if nn is not None:
    class TinyEducationalGRU(nn.Module):
        """Small from-scratch encoder/decoder used only as a development track."""

        def __init__(self, vocab_size: int, embedding_dim: int = 24, hidden_dim: int = 40):
            super().__init__()
            self.embedding = nn.Embedding(vocab_size, embedding_dim, padding_idx=0)
            self.encoder = nn.GRU(embedding_dim, hidden_dim, batch_first=True, bidirectional=True)
            self.hidden = nn.Linear(hidden_dim * 2, hidden_dim)
            self.decoder = nn.GRU(embedding_dim, hidden_dim, batch_first=True)
            self.output = nn.Linear(hidden_dim, vocab_size)

        def _initial_hidden(self, input_ids):
            _encoded, hidden = self.encoder(self.embedding(input_ids))
            hidden = torch.cat((hidden[-2], hidden[-1]), dim=-1)
            return torch.tanh(self.hidden(hidden)).unsqueeze(0)

        def forward(self, input_ids, target_ids):
            hidden = self._initial_hidden(input_ids)
            decoded, _ = self.decoder(self.embedding(target_ids[:, :-1]), hidden)
            logits = self.output(decoded)
            return logits.reshape(-1, logits.size(-1)), target_ids[:, 1:].reshape(-1)
else:
    class TinyEducationalGRU:  # pragma: no cover - only used when torch is absent
        def __init__(self, *_args, **_kwargs):
            raise ModelNotReady("PyTorch is not installed; the local generative development engine cannot run")


def _require_torch():
    if torch is None or nn is None:
        raise ModelNotReady(
            "PyTorch is not installed in this environment. Local extractive knowledge mode remains available; "
            "PyTorch training/inference is BLOCKED until the operator provisions PyTorch."
        )
    return torch


def _vocabulary(examples: list[dict], limit: int = 3500) -> list[str]:
    counts: dict[str, int] = {}
    for example in examples:
        for token in _tokens(str(example.get("question") or "") + " " + str(example.get("answer") or "")):
            counts[token] = counts.get(token, 0) + 1
    # Keep frequent tokens and a deterministic lexical tie-break.
    words = sorted(counts, key=lambda word: (-counts[word], word))[: max(0, limit - 4)]
    return ["<pad>", "<bos>", "<eos>", "<unk>", *words]


def _encode(text: str, vocab: list[str], maximum: int) -> list[int]:
    lookup = {word: index for index, word in enumerate(vocab)}
    unknown = lookup["<unk>"]
    values = [lookup.get(token, unknown) for token in _tokens(text)[: max(0, maximum - 2)]]
    return [lookup["<bos>"], *values, lookup["<eos>"]]


def _pause_requested(run_id: int) -> bool:
    ll = _ll()
    with ll.db() as connection:
        row = connection.execute("SELECT pause_requested,status FROM ll_training_runs WHERE id=?", (run_id,)).fetchone()
        return bool(row and (row["pause_requested"] or row["status"] == "PAUSED"))


def _run_update(run_id: int, **values: Any) -> None:
    ll = _ll()
    assignments = ",".join(f"{key}=?" for key in values)
    with ll.db() as connection:
        connection.execute(f"UPDATE ll_training_runs SET {assignments},updated_at=? WHERE id=?", (*values.values(), ll.now(), run_id))


def train_and_register(school_id: int, dataset_id: int, run_id: int) -> dict:
    """Train one controlled batch and register a STAGED, encrypted model.

    The caller must have authorized the dataset and run.  This function never
    promotes a model and never accepts student records as training examples.
    """
    ll = _ll()
    torch_module = _require_torch()
    with ll.db() as connection:
        dataset = connection.execute(
            "SELECT * FROM ll_training_datasets WHERE id=? AND school_id=?", (dataset_id, school_id),
        ).fetchone()
        run = connection.execute("SELECT * FROM ll_training_runs WHERE id=? AND school_id=?", (run_id, school_id)).fetchone()
        if not dataset or not run:
            raise ModelNotReady("Training dataset or run was not found")
        if dataset["status"] != "APPROVED":
            raise ModelNotReady("The training dataset has not been approved")
        if run["status"] in {"PAUSED", "CANCELLED"} or run["pause_requested"]:
            raise TrainingPaused("Training was paused before completion")
        payload = json.loads(ll.open_secret(dataset["payload"]).decode("utf-8"))
        examples = payload.get("examples") or []
        if not examples or any(not item.get("question") or not item.get("answer") for item in examples):
            raise ModelNotReady("The approved dataset has no usable question/answer examples")
        if any(item.get("contains_personal_data") or item.get("contains_marks") or item.get("contains_biometric_data") for item in examples):
            raise ModelNotReady("Sensitive examples are excluded from training")
    _run_update(run_id, status="RUNNING", error="", pause_requested=0)
    try:
        vocab = _vocabulary(examples)
        lookup = {word: index for index, word in enumerate(vocab)}
        max_input = 96
        max_target = 160
        encoded = [
            (_encode(item["question"], vocab, max_input), _encode(item["answer"], vocab, max_target))
            for item in examples
        ]
        epochs = int(payload.get("epochs") or 3)
        epochs = max(1, min(epochs, 10))
        batch_size = max(1, min(int(payload.get("batch_size") or 8), 16))
        device = torch_module.device("cuda" if torch_module.cuda.is_available() else "cpu")
        torch_module.manual_seed(1729)
        model = TinyEducationalGRU(len(vocab)).to(device)
        optimizer = torch_module.optim.Adam(model.parameters(), lr=0.01)
        final_loss = float("nan")
        for epoch in range(epochs):
            model.train()
            for start in range(0, len(encoded), batch_size):
                if _pause_requested(run_id):
                    _run_update(run_id, status="PAUSED", pause_requested=1)
                    raise TrainingPaused("Training paused between controlled batches")
                batch = encoded[start : start + batch_size]
                input_ids = torch_module.zeros((len(batch), max_input), dtype=torch_module.long)
                target_ids = torch_module.zeros((len(batch), max_target), dtype=torch_module.long)
                for row, (source_ids, answer_ids) in enumerate(batch):
                    input_ids[row, : len(source_ids)] = torch_module.tensor(source_ids, dtype=torch_module.long)
                    target_ids[row, : len(answer_ids)] = torch_module.tensor(answer_ids, dtype=torch_module.long)
                input_ids, target_ids = input_ids.to(device), target_ids.to(device)
                logits, targets = model(input_ids, target_ids)
                loss = torch_module.nn.functional.cross_entropy(logits, targets, ignore_index=lookup["<pad>"])
                optimizer.zero_grad()
                loss.backward()
                torch_module.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                optimizer.step()
                final_loss = float(loss.detach().cpu())
        metrics = {
            "examples": len(examples), "epochs": epochs, "batch_size": batch_size,
            "final_loss": final_loss, "device": str(device), "vocabulary_size": len(vocab),
            "evaluation": "development smoke metric only; not a claim of educational quality",
        }
        model.eval()
        state = {key: value.detach().cpu() for key, value in model.state_dict().items()}
        with tempfile.TemporaryFile() as handle:
            torch_module.save(state, handle)
            handle.seek(0)
            weights = handle.read()
        config = {
            "architecture": "tiny-educational-gru-v1", "vocab": vocab,
            "max_input": max_input, "max_target": max_target,
        }
        digest = hashlib.sha256(weights).hexdigest()
        with ll.db() as connection:
            next_version = int(connection.execute(
                "SELECT COALESCE(MAX(id),0)+1 FROM ll_models WHERE school_id=?", (school_id,),
            ).fetchone()[0])
            storage_name = ll.write_private_file(
                "model-weights", school_id, str(run["created_by"]), weights, f"model-v{next_version}.pt",
            )
            cursor = connection.execute(
                """INSERT INTO ll_models(school_id,version,status,storage_area,storage_name,weights_sha256,
                       config,metrics,training_run_id,created_by,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (school_id, f"v{next_version}", "STAGED", "model-weights", storage_name, digest,
                 json.dumps(config), json.dumps(metrics), run_id, str(run["created_by"]), ll.now()),
            )
            model_id = int(cursor.lastrowid)
            connection.execute("UPDATE ll_training_runs SET status='COMPLETED',model_id=?,updated_at=? WHERE id=?", (model_id, ll.now(), run_id))
            ll.audit(connection, {"external_user_id": str(run["created_by"])}, school_id, "Local model staged", f"model #{model_id}; run #{run_id}")
        return {"model_id": model_id, "weights_sha256": digest, "metrics": metrics, "status": "STAGED"}
    except TrainingPaused:
        raise
    except Exception as error:
        _run_update(run_id, status="FAILED", error=str(error)[:1000])
        raise


_TRAINING_THREADS: set[int] = set()
_TRAINING_LOCK = threading.Lock()


def _training_worker(school_id: int, dataset_id: int, run_id: int) -> None:
    try:
        train_and_register(school_id, dataset_id, run_id)
    except TrainingPaused:
        _run_update(run_id, status="PAUSED", pause_requested=1)
    except Exception as error:
        _run_update(run_id, status="FAILED", error=str(error)[:1000])
    finally:
        with _TRAINING_LOCK:
            _TRAINING_THREADS.discard(run_id)


def start_training(school_id: int, dataset_id: int, actor: str) -> dict:
    ll = _ll()
    with ll.db() as connection:
        dataset = connection.execute(
            "SELECT * FROM ll_training_datasets WHERE id=? AND school_id=?", (dataset_id, school_id),
        ).fetchone()
        if not dataset or dataset["status"] != "APPROVED":
            raise ModelNotReady("Approve the dataset before starting a controlled training run")
        active = connection.execute(
            "SELECT id FROM ll_training_runs WHERE school_id=? AND status IN ('QUEUED','RUNNING')", (school_id,),
        ).fetchone()
        if active:
            raise ModelNotReady("A training run is already active for this school")
        cursor = connection.execute(
            """INSERT INTO ll_training_runs(school_id,dataset_id,status,created_by,created_at,updated_at)
               VALUES(?,?, 'QUEUED',?,?,?)""",
            (school_id, dataset_id, actor, ll.now(), ll.now()),
        )
        run_id = int(cursor.lastrowid)
    with _TRAINING_LOCK:
        if run_id in _TRAINING_THREADS:
            raise ModelNotReady("This training run is already active")
        _TRAINING_THREADS.add(run_id)
    thread = threading.Thread(target=_training_worker, args=(school_id, dataset_id, run_id), daemon=True)
    thread.start()
    with ll.db() as connection:
        return dict(connection.execute("SELECT * FROM ll_training_runs WHERE id=?", (run_id,)).fetchone())


def pause_training(school_id: int, run_id: int) -> bool:
    ll = _ll()
    with ll.db() as connection:
        row = connection.execute(
            "SELECT * FROM ll_training_runs WHERE id=? AND school_id=?", (run_id, school_id),
        ).fetchone()
        if not row:
            return False
        connection.execute(
            "UPDATE ll_training_runs SET pause_requested=1,status='PAUSED',updated_at=? WHERE id=? AND status IN ('QUEUED','RUNNING')",
            (ll.now(), run_id),
        )
    return True


def _production(school_id: int):
    ll = _ll()
    with ll.db() as connection:
        return connection.execute(
            "SELECT * FROM ll_models WHERE school_id=? AND status='PRODUCTION' ORDER BY id DESC LIMIT 1", (school_id,),
        ).fetchone()


def model_status(school_id: int | None = None) -> dict:
    """Return non-sensitive fallback status publicly; school status only when asked."""
    result = {
        "status": "LOCAL_KNOWLEDGE_MODE", "operating_mode": "LOCAL KNOWLEDGE MODE",
        "model_status": "MODEL NOT READY", "fallback_available": True,
        "external_ai_providers": False, "torch_available": torch is not None,
    }
    if school_id is None:
        result["reason"] = "Authenticated school status is available through the LearnLive AI API"
        return result
    try:
        ll = _ll()
        with ll.db() as connection:
            production = connection.execute(
                "SELECT * FROM ll_models WHERE school_id=? AND status='PRODUCTION'", (school_id,),
            ).fetchone()
            active = connection.execute(
                "SELECT id,status FROM ll_training_runs WHERE school_id=? AND status IN ('QUEUED','RUNNING') ORDER BY id DESC LIMIT 1",
                (school_id,),
            ).fetchone()
            datasets = connection.execute(
                "SELECT status,COUNT(*) AS count FROM ll_training_datasets WHERE school_id=? GROUP BY status", (school_id,),
            ).fetchall()
        if production:
            try:
                if torch is None:
                    raise ModelNotReady("PyTorch is not installed")
                path = ll._storage_path(production["storage_area"], production["storage_name"], school_id, str(production["created_by"]))
                if not path.is_file():
                    raise ModelNotReady("Registered weights are missing")
                weights = ll.open_secret(path.read_bytes())
                if hashlib.sha256(weights).hexdigest() != production["weights_sha256"]:
                    raise ModelNotReady("Registered weights failed their integrity check")
            except Exception as error:
                result["model_version"] = production["version"]
                result["reason"] = f"Production model is not ready: {error}; local knowledge mode remains available"
            else:
                result.update({
                    "status": "LOCAL_AI_MODEL", "operating_mode": "LOCAL AI MODEL", "model_status": "READY",
                    "model_version": production["version"], "model_id": production["id"],
                    "reason": "A registered local model is production; every response still requires source-grounding checks",
                })
        elif active:
            result.update({
                "status": "MODEL_TRAINING", "operating_mode": "MODEL TRAINING", "model_status": "TRAINING",
                "training_run_id": active["id"], "reason": "A controlled local training run is active; knowledge mode remains available",
            })
        else:
            result["reason"] = "No approved production generative model is registered; local knowledge mode is available"
            result["datasets"] = {row["status"]: row["count"] for row in datasets}
        return result
    except Exception as error:
        result["reason"] = f"Model registry unavailable: {error}"
        return result


def _load_production(school_id: int):
    ll = _ll()
    row = _production(school_id)
    if not row:
        raise ModelNotReady("No approved production local model is registered; use local knowledge mode")
    torch_module = _require_torch()
    config = json.loads(row["config"] or "{}")
    path = ll._storage_path(row["storage_area"], row["storage_name"], school_id, str(row["created_by"]))
    if not path.is_file():
        raise ModelNotReady("Registered local model weights are missing")
    weights = ll.open_secret(path.read_bytes())
    if hashlib.sha256(weights).hexdigest() != row["weights_sha256"]:
        raise ModelNotReady("Registered local model weights failed their integrity check")
    try:
        state = torch_module.load(io.BytesIO(weights), map_location="cpu", weights_only=True)
    except TypeError as error:
        raise ModelNotReady(f"This PyTorch version cannot safely load the registry weights: {error}")
    model = TinyEducationalGRU(len(config["vocab"])).to(torch_module.device("cpu"))
    model.load_state_dict(state)
    model.eval()
    return model, config


def run_local_model(question: str, sources: list[dict], mode: str, school_id: int) -> dict:
    """Run the registered local GRU and reject unsupported generated text."""
    del mode  # The development track currently uses the same grounded decoder for all modes.
    torch_module = _require_torch()
    model, config = _load_production(school_id)
    vocab = config["vocab"]
    lookup = {word: index for index, word in enumerate(vocab)}
    input_ids = _encode(question, vocab, int(config.get("max_input") or 96))
    tensor = torch_module.tensor([input_ids], dtype=torch_module.long)
    with torch_module.no_grad():
        hidden = model._initial_hidden(tensor)
        generated = [lookup["<bos>"]]
        for _ in range(int(config.get("max_target") or 160)):
            step = torch_module.tensor([[generated[-1]]], dtype=torch_module.long)
            decoded, hidden = model.decoder(model.embedding(step), hidden)
            logits = model.output(decoded[:, -1, :])
            next_token = int(torch_module.argmax(logits, dim=-1).item())
            if next_token == lookup["<eos>"]:
                break
            if next_token >= 4:
                generated.append(next_token)
    reverse = {index: word for word, index in lookup.items()}
    answer = " ".join(reverse.get(token, "<unk>") for token in generated[1:] if token >= 4).strip()
    if not validate_generated_answer(answer, sources):
        raise UngroundedModelResponse("The local model response was not sufficiently grounded in approved sources; no generated answer was returned")
    return {
        "answer": answer[:12000], "model_status": "LOCAL_AI_MODEL", "operating_mode": "LOCAL AI MODEL",
        "grounding": "lexical_source_check_passed", "model_version": _production(school_id)["version"],
        "notice": "Small local development model output passed a lexical source check; verify it with the cited approved material and your teacher.",
    }
