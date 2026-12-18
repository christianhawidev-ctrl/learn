"""Educational Brain Lab content and GLB node mapping.

The geometry is third-party BodyParts3D-derived material; see public/models/
ATTRIBUTION.md and BodyParts3D-LICENSE.txt.  Text is intentionally marked as a
 draft pending review by a qualified anatomist/clinician.
"""
from __future__ import annotations

import json
import struct
from pathlib import Path

from app import main as core

REVIEW_STATUS = "DRAFT — requires review by a qualified anatomist or clinician"


def _item(identifier, name, location, functions, beginner, intermediate, advanced, examples, question, options, answer, explanation):
    return {
        "id": identifier, "name": name, "location": location, "functions": functions,
        "beginner": beginner, "intermediate": intermediate, "advanced": advanced,
        "everyday_examples": examples, "review_status": REVIEW_STATUS,
        "related_lessons": [f"/brain-lab?structure={identifier}", f"/ai-assistant?subject=Biology&structure={identifier}"],
        "quiz": [{"question": question, "options": options, "answer": answer, "explanation": explanation}],
    }


STRUCTURES = [
    _item("frontal-lobe", "Frontal lobe", "Anterior part of each cerebral hemisphere, behind the forehead.",
          ["Voluntary movement planning", "Working memory and decision-making", "Speech production in the dominant hemisphere"],
          "The frontal lobe helps you plan, choose and start actions.",
          "It works with other regions to coordinate goals, attention and movement rather than acting as a single 'logic centre'.",
          "The primary motor cortex is posterior to the premotor and prefrontal areas; Broca's area is classically associated with speech production in the dominant hemisphere.",
          "Planning a route before walking, or stopping to choose an answer.",
          "Which activity is most associated with the frontal lobe?", ["Planning a route", "Detecting light", "Maintaining balance automatically"], 0,
          "Frontal regions support planning and voluntary action; vision is primarily occipital and balance is coordinated with the cerebellum."),
    _item("parietal-lobe", "Parietal lobe", "Behind the frontal lobe and above the temporal lobe in each hemisphere.",
          ["Somatosensory processing", "Spatial awareness and sensorimotor integration"],
          "It helps you understand where your body and objects are in space.",
          "The postcentral gyrus receives somatosensory input, while nearby regions integrate touch, position and visual-spatial information.",
          "Parietal networks contribute to body schema and visually guided action; they do not store memories by themselves.",
          "Reaching for a cup without looking directly at it.",
          "Which sense is primarily processed in the postcentral gyrus?", ["Touch and body position", "Sound only", "Smell only"], 0,
          "The postcentral gyrus is the primary somatosensory cortex."),
    _item("temporal-lobe", "Temporal lobe", "Lower side region of each cerebral hemisphere, near the ears.",
          ["Auditory processing", "Language comprehension in the dominant hemisphere", "Memory interactions with the hippocampus"],
          "It helps you make sense of sounds and language.",
          "Auditory cortex is present here, and medial temporal structures participate in memory; language areas are lateralized in many people.",
          "Wernicke's area is classically linked to comprehension in the dominant hemisphere, while hippocampal interactions support declarative memory.",
          "Understanding a teacher's explanation or recognizing a familiar voice.",
          "Which structure is closely involved in forming new declarative memories?", ["Hippocampus", "Occipital lobe", "Cerebellum"], 0,
          "The hippocampus is essential for forming many new declarative memories."),
    _item("occipital-lobe", "Occipital lobe", "Back of each cerebral hemisphere.",
          ["Primary visual processing", "Visual feature integration"],
          "It is the main visual processing area at the back of the brain.",
          "The primary visual cortex receives input from the eyes through the visual pathway and sends information to other visual areas.",
          "Visual processing is distributed across occipital and temporal/parietal networks; it is not a camera-like recording device.",
          "Seeing the board and recognizing shapes and colours.",
          "Which lobe contains the primary visual cortex?", ["Occipital lobe", "Frontal lobe", "Cerebellum"], 0,
          "The primary visual cortex is in the occipital lobe."),
    _item("cerebellum", "Cerebellum", "Behind the brainstem, beneath the occipital lobes.",
          ["Coordination of movement", "Balance and motor learning"],
          "It helps movements be smooth, accurate and well timed.",
          "The cerebellum compares intended and actual movement and supports motor learning; it does not initiate voluntary movement by itself.",
          "It has extensive connections with motor, sensory and cognitive networks and contributes to precision and timing.",
          "Catching a ball or adjusting your posture while walking.",
          "What is a major cerebellar role?", ["Coordinating and refining movement", "Producing hormones only", "Seeing colours"], 0,
          "The cerebellum refines movement, balance and motor learning."),
    _item("brainstem", "Brainstem", "Connects the brain with the spinal cord; includes midbrain, pons and medulla.",
          ["Relay of signals", "Regulation of vital autonomic functions", "Arousal and reflex pathways"],
          "It helps keep essential body functions working and passes messages between the brain and body.",
          "The midbrain, pons and medulla contain pathways and nuclei involved in movement, sensation, breathing, heart rate and arousal.",
          "The reticular formation contributes to arousal; cranial nerve nuclei and autonomic circuits have distinct regional roles.",
          "Breathing and heart rate continuing during sleep.",
          "Which structure links the brain with the spinal cord?", ["Brainstem", "Hippocampus", "Thalamus"], 0,
          "The brainstem is the major brain–spinal cord connection and contains vital regulatory circuits."),
    _item("hippocampus", "Hippocampus", "Medial temporal lobe, one on each side of the brain.",
          ["Formation of new declarative memories", "Spatial navigation and memory consolidation"],
          "It helps you form new memories of facts and experiences.",
          "The hippocampus works with surrounding medial temporal cortex and other regions during encoding and consolidation.",
          "It is not the permanent storage site for every memory; distributed cortical networks contribute to long-term storage.",
          "Remembering what happened at school today.",
          "Which structure is especially important for forming new declarative memories?", ["Hippocampus", "Occipital lobe", "Pons"], 0,
          "Hippocampal circuits are central to declarative memory formation."),
    _item("amygdala", "Amygdala", "Deep in the medial temporal lobe, ahead of the hippocampus.",
          ["Emotional salience and threat learning", "Links emotions with memory and behaviour"],
          "It helps the brain notice emotionally important or potentially dangerous things.",
          "The amygdala is a group of nuclei with roles in learning, salience and emotional regulation, not just a simple 'fear centre'.",
          "Its interactions with the hippocampus and prefrontal cortex influence memory consolidation and emotional responses.",
          "Feeling alert when you hear a sudden sound.",
          "Which structure is involved in emotional salience and threat learning?", ["Amygdala", "Cerebellum", "Occipital lobe"], 0,
          "The amygdala has important roles in emotional learning and salience."),
    _item("thalamus", "Thalamus", "Deep near the centre of the brain, above the brainstem.",
          ["Relay and integration of sensory and motor signals", "Regulation of cortical activity and arousal"],
          "It acts like a switching and sorting centre for many signals travelling to the cortex.",
          "Most sensory pathways relay through thalamic nuclei before reaching cortex; olfaction is a major exception.",
          "Thalamic nuclei have distinct sensory, motor and limbic functions and participate in sleep–wake and attention networks.",
          "Sensations being sorted and passed on to different brain areas.",
          "Which structure is a major relay to the cerebral cortex?", ["Thalamus", "Cerebellum", "Amygdala"], 0,
          "The thalamus relays and integrates many signals to and from cortex."),
    _item("hypothalamus", "Hypothalamus", "Below the thalamus, above the brainstem and near the pituitary gland.",
          ["Homeostasis", "Autonomic and endocrine regulation", "Hunger, thirst, temperature and sleep–wake regulation"],
          "It helps keep the body's internal conditions balanced.",
          "The hypothalamus monitors internal signals and coordinates responses through autonomic pathways and the pituitary gland.",
          "Its nuclei regulate functions including temperature, fluid balance, feeding and circadian output; it is not a single switch.",
          "Feeling thirsty or shivering to stay warm.",
          "Which structure helps regulate temperature and other internal balances?", ["Hypothalamus", "Occipital lobe", "Cerebellum"], 0,
          "The hypothalamus is central to homeostatic and endocrine regulation."),
]


def region_for_node(node_name: str) -> str | None:
    name = node_name.lower()
    # Deep structures are checked before cortical gyri so parahippocampal
    # cortex is not accidentally labelled as hippocampus.
    if name.endswith("hippocampus"):
        return "hippocampus"
    if "amygdala" in name:
        return "amygdala"
    if name.endswith("thalamus"):
        return "thalamus"
    if any(part in name for part in ("hypothalamus", "mammillary", "tuber-cinereum")):
        return "hypothalamus"
    if "cerebellum" in name:
        return "cerebellum"
    if any(part in name for part in ("midbrain", "pons", "medulla", "cerebral-peduncles", "cerebral-aqueduct")):
        return "brainstem"
    if "occipital" in name:
        return "occipital-lobe"
    if any(part in name for part in ("temporal", "fusiform", "parahippocampal", "insula")):
        return "temporal-lobe"
    if any(part in name for part in ("parietal", "supramarginal", "angular", "postcentral", "precuneus")):
        return "parietal-lobe"
    if any(part in name for part in ("frontal", "precentral", "orbital-and-straight")):
        return "frontal-lobe"
    return None


def model_nodes() -> list[str]:
    path = Path(core.BASE).parent / "public" / "models" / "brain.glb"
    data = path.read_bytes()
    if data[:4] != b"glTF":
        raise ValueError("Brain model is not a GLB")
    length, kind = struct.unpack_from("<II", data, 12)
    if kind != 0x4E4F534A:
        raise ValueError("Brain model has no JSON chunk")
    document = json.loads(data[20:20 + length])
    return [node.get("name", "") for node in document.get("nodes", []) if node.get("name")]


def structures_with_nodes() -> list[dict]:
    nodes = model_nodes()
    result = []
    for structure in STRUCTURES:
        item = dict(structure)
        item["node_names"] = [node for node in nodes if region_for_node(node) == item["id"]]
        result.append(item)
    return result
