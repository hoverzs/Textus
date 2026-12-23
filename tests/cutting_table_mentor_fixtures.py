"""Közös próbaadatok a mentortesztekhez (nem tesztfájl).

A bibliai szöveg szándékosan helyőrző, nem valódi fordítás. A 2Sám 12
csak igehelyként szerepel, tesztmunkamenetben.
"""

from __future__ import annotations

import itertools
import json
from typing import Any

from cutting_table_data import (
    CUTTING_TABLE_KEY,
    active_working_copy,
    add_motif,
    add_occurrence,
    add_rehearsal,
    add_scene,
    add_segment,
    create_working_copy,
    update_occurrence,
    update_scene,
    update_segment,
    update_unit,
)
from cutting_table_mentor_context import BibleInput, MentorSubject, build_request
from cutting_table_mentor_rules import default_rule_package

PREVIOUS_TEXT = "Dávid nem mentegetőzik tovább."
TARGET_TEXT = "Dávid őszinteségével talán kiérdemelte Isten bocsánatát."
NEXT_TEXT = "Nátán ezután az Úr nevében szól."
MAIN_IDEA = "Isten Nátán szavával Dávid saját ítéletét fordítja vissza rá."

# Egyedi próbaszavak: egyik sem kerülhet ki.
PROBES = {
    "private_note": "PROBA_PRIVAT_JEGYZET_7Q",
    "source_note": "PROBA_FORRASHELY_3K Kovács beszélgetés",
    "scene_note": "PROBA_JELENETJEGYZET_9X",
    "perspective": "PROBA_NEZOPONT_2W",
    "sensory_detail": "PROBA_ERZEKELES_5Z",
    "scene_title": "PROBA_JELENETCIM_4V",
    "own_impression": "PROBA_BENYOMAS_8M",
    "listener_feedback": "PROBA_HALLGATO_6N",
    "key_sentence": "PROBA_KULCSMONDAT_1P",
    "working_title": "PROBA_MUNKACIM_6T",
    "appearance": "PROBA_MEGJELENES_2H",
    "meaning": "PROBA_JELENTES_4J",
    "other_copy": "PROBA_MASIK_PELDANY_0R",
}


def ids(prefix: str):
    counter = itertools.count(1)
    return lambda: f"{prefix}{next(counter)}"


def placeholder_passage(last: int = 13, first: int = 1) -> str:
    return "\n".join(f"{n}. Helyőrző versszöveg {n}." for n in range(first, last + 1))


def ruf_bible(**overrides: Any) -> BibleInput:
    data = {
        "reference": "2Sám 12,1-13",
        "translation": "RÚF 2014",
        "passage_text": placeholder_passage(),
        "source_type": "external_api",
        "fetched_reference": "2Sám 12,1-13",
    }
    data.update(overrides)
    return BibleInput(**data)


def build_state(*, with_probes: bool = False, unit_passage: str = "2Sám 12,13") -> tuple[dict, str, dict[str, str]]:
    """Egy munkapéldány: egy jelenet három részlettel (előző, cél, következő)."""
    state: dict = {}
    create_working_copy(
        state,
        model="seven_point",
        layer="points",
        fingerprint="fp",
        reference="2Sám 12,1-13",
        units=[{"source_key": f"k{i}", "title": f"Pont {i}", "text": f"szöveg {i}"} for i in range(2)],
        id_factory=ids("COPYUUID"),
    )
    copy = active_working_copy(state[CUTTING_TABLE_KEY])
    cid = copy["id"]
    unit_id = copy["units"][0]["id"]
    update_unit(state, cid, unit_id, passage=unit_passage)
    scene_id = add_scene(state, cid, unit_id, title="", id_factory=ids("SCENEUUID"))
    seg_ids = ids("SEGUUID")
    first = [g for g in active_working_copy(state[CUTTING_TABLE_KEY])["segments"] if g["scene_id"] == scene_id][0]
    update_segment(state, cid, first["id"], text=PREVIOUS_TEXT)
    target = add_segment(state, cid, scene_id, text=TARGET_TEXT, id_factory=seg_ids)
    nxt = add_segment(state, cid, scene_id, text=NEXT_TEXT, id_factory=seg_ids)
    refs = {"copy": cid, "unit": unit_id, "scene": scene_id, "previous": first["id"], "target": target, "next": nxt}
    if with_probes:
        update_segment(state, cid, target, private_note=PROBES["private_note"], source_note=PROBES["source_note"])
        update_segment(state, cid, first["id"], private_note=PROBES["private_note"])
        update_scene(
            state,
            cid,
            scene_id,
            title=PROBES["scene_title"],
            note=PROBES["scene_note"],
            perspective=PROBES["perspective"],
            sensory_detail=PROBES["sensory_detail"],
        )
        update_segment(state, cid, target, origin="imagined")
        update_unit(state, cid, unit_id, key_sentence=PROBES["key_sentence"], working_title=PROBES["working_title"])
        motif_id = add_motif(state, cid, name="kapu", id_factory=ids("MOTIFUUID"))
        refs["motif"] = motif_id
        occ = add_occurrence(state, cid, motif_id, unit_id, scene_id=scene_id, id_factory=ids("OCCUUID"))
        update_occurrence(state, cid, occ, appearance=PROBES["appearance"], meaning=PROBES["meaning"])
        add_rehearsal(
            state,
            cid,
            scope="scene",
            scene_id=scene_id,
            own_impression=PROBES["own_impression"],
            listener_feedback=PROBES["listener_feedback"],
            id_factory=ids("REHUUID"),
        )
        # Egy második munkapéldány, amely nem aktív és nem mehet ki.
        table = state[CUTTING_TABLE_KEY]
        other = json.loads(json.dumps(active_working_copy(table)))
        other["id"] = "OTHERCOPY"
        for seg in other["segments"]:
            seg["text"] = PROBES["other_copy"]
        table["copies"].append(other)
    return state, cid, refs


def current_copy(state: dict) -> dict:
    return active_working_copy(state[CUTTING_TABLE_KEY])


def make_request(
    state: dict,
    refs: dict[str, str],
    *,
    view: str = "scenes",
    bible: BibleInput | None = None,
    package=None,
    main_idea: str = MAIN_IDEA,
    intent: str = "observation",
    **subject: Any,
):
    if view == "scenes":
        subject.setdefault("unit_id", refs["unit"])
    return build_request(
        package or default_rule_package(),
        view=view,
        subject=MentorSubject(**subject),
        copy=current_copy(state),
        bible=bible or ruf_bible(),
        main_idea=main_idea,
        intent=intent,
    )


def build_sermon() -> tuple[dict, str, dict[str, str]]:
    """Kétpontos beszéd jelölésekkel: két jelenet, egy motívum két
    előfordulása, szerep, feszültség, Fordulat, Örömhír, képi mondatok."""
    state, cid, refs = build_state()
    copy = current_copy(state)
    first_scene, second_unit = refs["scene"], copy["units"][1]["id"]
    second_scene = add_scene(state, cid, second_unit, title="", id_factory=ids("SCENE2UUID"))
    blank = next(g for g in current_copy(state)["segments"] if g["scene_id"] == second_scene)
    update_segment(state, cid, blank["id"], text="A kapu most belülről nyílik.", is_image=True, turn=True)
    last = add_segment(state, cid, second_scene, text="Isten nem hagyja kint a fiát.", id_factory=ids("SEG2UUID"))
    update_segment(state, cid, last, gospel=True)
    update_segment(state, cid, refs["next"], text="A kapu előtt áll, és nem mer kopogni.", is_image=True)
    update_scene(state, cid, first_scene, role="tension", tension=4)
    update_scene(state, cid, second_scene, role="custom", role_custom="Hazaérkezés")
    motif = add_motif(state, cid, name="kapu", id_factory=ids("MOTIFUUID"))
    add_occurrence(state, cid, motif, refs["unit"], scene_id=first_scene, id_factory=ids("OCC1UUID"))
    second = add_occurrence(state, cid, motif, second_unit, scene_id=second_scene, id_factory=ids("OCC2UUID"))
    update_occurrence(state, cid, second, development="deepens")
    refs |= {"unit2": second_unit, "scene2": second_scene, "image2": blank["id"], "last": last, "motif": motif}
    return state, cid, refs


def response(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "allapot": "ellenorizendo",
        "cel": "r2",
        "forrasok": ["v1"],
        "megfigyeles": "A 13. versben Dávid megvallja a vétkét, majd Nátán közli az Úr bocsánatát.",
        "kerdes": "Mire alapozod az érdem és a bocsánat közti kapcsolatot?",
        "proba": "Olvasd fel a két megszólalást egymás után.",
        "valtozat": None,
    }
    data.update(overrides)
    return data


class FakeGenerate:
    """Hálózat nélküli hívó: rögzíti a hívásokat, előre megadott választ ad."""

    def __init__(self, reply: Any = None, *, raises: Exception | None = None):
        self.reply = reply
        self.raises = raises
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __call__(
        self,
        prompt,
        enable_google_search=False,
        *,
        tab_label="unknown",
        use_cache=True,
        system_bundle=None,
        include_brevity_directive=True,
        truncation_message=None,
        truncation_notice_mode="always",
        incomplete_response_message=None,
        bypass_cooldown=False,
        max_output_tokens=None,
        response_mime_type=None,
        response_schema=None,
        temperature=None,
        timeout_s=None,
    ):
        self.calls.append(
            (
                prompt,
                {
                    "tab_label": tab_label,
                    "system_bundle": system_bundle,
                    "include_brevity_directive": include_brevity_directive,
                    "truncation_notice_mode": truncation_notice_mode,
                    "incomplete_response_message": incomplete_response_message,
                    "max_output_tokens": max_output_tokens,
                    "response_mime_type": response_mime_type,
                    "response_schema": response_schema,
                    "temperature": temperature,
                },
            )
        )
        if self.raises is not None:
            raise self.raises
        if isinstance(self.reply, dict):
            return json.dumps(self.reply, ensure_ascii=False)
        return self.reply
