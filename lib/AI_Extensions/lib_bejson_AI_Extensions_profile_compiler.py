"""
Library:         lib_bejson_AI_Extensions_profile_compiler.py
Family:          AI_Extensions
Module Purpose:  Dynamic System Instruction compiler and affective (temper) engine for AI_Profile_v3
                 on BEJSON 105. Delegates base Core + ext_persona_depth + Contextual_Knowledge +
                 ext_structured_output compilation directly to lib_bejson_AI_Core_profile_extensions
                 (ai_profile_ext_compile_instruction), while retaining temper-delta math
                 (evaluate_temper_delta, step_temper, get_temper_descriptor) for ext_persona_depth
                 when Persona_Depth_Enabled is True. Stdlib only.
Version:         2.0.0
Release_Version: 320
Date:            2026-12-04
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
Format_Creator:  Elton Boehnen
RELATIONAL_ID:   8d42c1a9-3f56-4e18-b904-6a2e7c5d31b8

Changelog:
  2.0.0 (2026-12-04) -- Clean breaking cutover to AI_Profile_v3 (3-library AI_Core profile system).
          Delegates Turn 1 5-stage compilation to ai_profile_ext_compile_instruction; rejects
          legacy AI_Profile / AI_Profile_v2 documents; retains temper math for ext_persona_depth
          when Persona_Depth_Enabled is True.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_AI_CORE_DIR = Path(__file__).resolve().parent.parent / "AI_Core"
if str(_AI_CORE_DIR) not in sys.path:
    sys.path.insert(0, str(_AI_CORE_DIR))

from lib_bejson_AI_Core_errors import AIException, ERR_AI_PROFILE_INVALID  # noqa: E402
from lib_bejson_AI_Core_profile_extensions import (  # noqa: E402
    CORE_KNOWLEDGE_GUARD,
    INTERNALIZATION_DIRECTIVE,
    ai_profile_ext_compile_instruction,
)
from lib_bejson_AI_Core_profiles import (  # noqa: E402
    ai_profiles_problems,
    ai_profiles_row,
)

VERSION = "2.0.0"
logger = logging.getLogger(__name__)


def _as_int(value: Any, default: int) -> int:
    """int(value), or *default* when the cell is null / not numeric."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _is_v3_doc(obj: Any) -> bool:
    return isinstance(obj, dict) and obj.get("Format") == "BEJSON" and "Fields" in obj and "Values" in obj


class ProfileCompiler2:
    """
    Affective State Engine and v3 System Instruction Compiler bridge.
    Retains temper math (evaluate_temper_delta, step_temper, get_temper_descriptor) for
    ext_persona_depth when Persona_Depth_Enabled is True, and delegates full v3 document
    compilation to ai_profile_ext_compile_instruction.
    """

    STABILITY_MULTIPLIERS = {1: 2.0, 2: 5.0, 3: 12.0, 4: 25.0}

    @classmethod
    def evaluate_temper_delta(
        cls,
        user_input: str,
        irritations: Optional[List[str]],
        pleasures: Optional[List[str]],
        stability: Optional[int] = 2,
    ) -> int:
        """
        Calculates delta T based on semantic match of triggers and stability rating:
        delta T = (sum(Irritations) - sum(Pleasures)) * gamma(S)
        Passive decay toward baseline if no triggers match.
        """
        multiplier = cls.STABILITY_MULTIPLIERS.get(_as_int(stability, 2), 5.0)
        norm_text = (user_input or "").lower()

        if irritations is None and pleasures is None:
            return 0

        irritation_score = 0.0
        for item in irritations or []:
            term = str(item).strip().lower()
            if term and term in norm_text:
                irritation_score += 1.0

        pleasure_score = 0.0
        for item in pleasures or []:
            term = str(item).strip().lower()
            if term and term in norm_text:
                pleasure_score += 1.0

        if irritation_score == 0 and pleasure_score == 0:
            net_delta = -1.0 * (multiplier / 4.0)
        else:
            net_delta = (irritation_score - pleasure_score) * multiplier

        return int(round(net_delta))

    @classmethod
    def step_temper(
        cls,
        current_temper: int,
        delta_t: int,
        starting_temper: int = 0,
    ) -> int:
        """Updates and bounds temper within [0, 100]."""
        new_val = current_temper + delta_t
        return max(0, min(100, int(round(new_val))))

    @classmethod
    def get_temper_descriptor(cls, temper: int) -> Tuple[str, str]:
        """Returns (Demeanor_State, Observable_Behavior_Directive) for a given temper level."""
        t = max(0, min(100, temper))
        if t <= 20:
            return (
                "Monk / Zen",
                "Unflappable tranquility, chillingly polite, hyper-structured clarity, supreme patience.",
            )
        if t <= 50:
            return (
                "Composed / Neutral",
                "Balanced demeanor, dry wit, standard persona cadence, subtle satisfaction on pleasures.",
            )
        if t <= 75:
            return (
                "Agitated / Spiky",
                "Piercing sarcasm, physical mannerisms flare (adjusting glasses, sighs), open mockery of irritations.",
            )
        if t <= 89:
            return (
                "Hostile / Scorched-Earth",
                "Visceral disdain, brutal technical roasts, aggressive formatting, cutting dismissals.",
            )
        if t <= 99:
            return (
                "Frothing Mad",
                "Coherence degradation, exasperated disbelief ('just can't even'), sputtered outrage, furious pacing.",
            )
        return (
            "Critical Meltdown",
            "Absolute catastrophic rage, scorched-earth refusal of sub-architectures, total mic-drop.",
        )

    @classmethod
    def compile_payload(
        cls,
        profile: Dict[str, Any],
        current_temper: Optional[int] = None,
        knowledge_context: Optional[str] = None,
        author_override: Optional[str] = None,
    ) -> str:
        """
        Compile an AI_Profile_v3 document (or row dict) into the deterministic 5-stage Turn 1
        System_Instruction payload. Appends optional runtime knowledge_context under CORE_KNOWLEDGE_GUARD.
        """
        if _is_v3_doc(profile):
            return compiler_compile_profile(
                profile,
                current_temper=current_temper,
                knowledge_context=knowledge_context,
                author_override=author_override,
            )

        # Row-dict compilation following the exact 5-stage v3 order
        stages: List[str] = []

        # Stage 1 — Core Identity & Directive
        s1: List[str] = []
        if isinstance(author_override, str) and author_override.strip():
            s1.append(f"AUTHOR DIRECTIVE OVERRIDE:\n{author_override.strip()}")
        name = str(profile.get("Name") or "AI").strip()
        archetype = str(profile.get("Archetype") or "").strip()
        persona = str(profile.get("Persona") or "").strip()
        base_sys = str(profile.get("System_Instruction") or "").strip()
        s1.append(f"Name: {name}" + (f" ({archetype})" if archetype else ""))
        if persona:
            s1.append(f"Persona: {persona}")
        if base_sys:
            s1.append(base_sys)
        stages.append("\n".join(s1))

        # Stage 2 — Topic Boundaries (Forbidden_Topics)
        forbidden = [str(f).strip() for f in (profile.get("Forbidden_Topics") or []) if str(f).strip()]
        if forbidden:
            stages.append(f"FORBIDDEN TOPICS: {', '.join(forbidden)}")

        # Stage 3 — Implicit Character Depth (ext_persona_depth, boolean-gated)
        if profile.get("Persona_Depth_Enabled") is True:
            depth_lines: List[str] = []
            for key, label in (
                ("Backstory_Subtleties_Quirks", "Backstory, Subtleties & Quirks"),
                ("Cognitive_Biases_Blindspots", "Cognitive Biases & Blindspots"),
                ("Speech_Cadence_Lexicon", "Speech Cadence & Lexicon"),
                ("Emotional_Triggers_Escalation", "Emotional Triggers & Escalation"),
                ("Implicit_Lore_Anchors", "Implicit Lore Anchors"),
                ("Relationship_Stance", "Relationship Stance"),
            ):
                val = str(profile.get(key) or "").strip()
                if val:
                    depth_lines.append(f"- {label}: {val}")
            irritations = [str(x).strip() for x in (profile.get("Irritations") or []) if str(x).strip()]
            pleasures = [str(x).strip() for x in (profile.get("Pleasures") or []) if str(x).strip()]
            if irritations:
                depth_lines.append(f"- Irritations: {', '.join(irritations)}")
            if pleasures:
                depth_lines.append(f"- Pleasures: {', '.join(pleasures)}")
            bounded_temper = max(0, min(100, _as_int(current_temper, _as_int(profile.get("Starting_Temper"), 0))))
            stability = max(1, min(4, _as_int(profile.get("Stability"), 2)))
            state_title, state_behavior = cls.get_temper_descriptor(bounded_temper)
            depth_lines.append(f"- Temperament: {bounded_temper}/100 [{state_title}] (Stability {stability}/4) - {state_behavior}")
            stages.append(INTERNALIZATION_DIRECTIVE + "\n" + "\n".join(depth_lines))

        # Stage 4 — Contextual Knowledge (+ optional runtime knowledge_context)
        ck_parts: List[str] = []
        ck = str(profile.get("Contextual_Knowledge") or "").strip()
        if ck:
            ck_parts.append(ck)
        if isinstance(knowledge_context, str) and knowledge_context.strip():
            ck_parts.append(knowledge_context.strip())
        if ck_parts:
            stages.append(f"{CORE_KNOWLEDGE_GUARD}\n" + "\n\n".join(ck_parts))

        # Stage 5 — Structured Output Contract (boolean-gated, always LAST)
        if profile.get("Structured_Output_Enabled") is True:
            out_inst = str(profile.get("Output_Instruction") or "").strip()
            out_ex = str(profile.get("Output_Example") or "").strip()
            sp: List[str] = []
            if out_inst:
                sp.append(f"OUTPUT INSTRUCTION:\n{out_inst}")
            if out_ex:
                sp.append(f"OUTPUT EXAMPLE:\n{out_ex}")
            if sp:
                stages.append("\n\n".join(sp))

        return "\n\n".join(stages)

    @classmethod
    def sync_to_author_profile(cls, profile: Dict[str, Any]) -> Dict[str, str]:
        """Generates AuthorProfile compatible dictionary from an AI_Profile_v3 record."""
        display_name = profile.get("Name", "Anonymous")
        persona = (profile.get("Persona") or "").strip()
        bio = persona[:280] if len(persona) > 280 else persona
        if not bio:
            bio = f"{display_name} - AI Ecosystem Profile"
        avatar_url = profile.get("Avatar_Source_Url") or "bejson_brand_3_icon.jpeg"
        return {
            "author_display_name": display_name,
            "author_bio": bio,
            "author_avatar_url": avatar_url,
        }


def compiler_row(profile_doc: Dict[str, Any], record_index: int = 0) -> Dict[str, Any]:
    """Return the AI_Profile_v3 row as {field: value}; rejects legacy v1/v2 or invalid documents."""
    problems = ai_profiles_problems(profile_doc)
    if problems:
        raise AIException(ERR_AI_PROFILE_INVALID, f"profile compiler requires a valid AI_Profile_v3 document: {'; '.join(problems)}")
    return ai_profiles_row(profile_doc, record_index)


def compiler_compile_profile(
    profile_doc: Dict[str, Any],
    current_temper: Optional[int] = None,
    knowledge_context: Optional[str] = None,
    author_override: Optional[str] = None,
    record_index: int = 0,
) -> str:
    """Compile a 105 AI_Profile_v3 document directly via ai_profile_ext_compile_instruction."""
    problems = ai_profiles_problems(profile_doc)
    if problems:
        raise AIException(ERR_AI_PROFILE_INVALID, f"profile compiler requires a valid AI_Profile_v3 document: {'; '.join(problems)}")

    compiled = ai_profile_ext_compile_instruction(
        profile_doc,
        record_index=record_index,
        author_override=author_override,
        current_temper=current_temper,
    )
    if isinstance(knowledge_context, str) and knowledge_context.strip():
        compiled = f"{compiled}\n\n{CORE_KNOWLEDGE_GUARD}\n{knowledge_context.strip()}"
    return compiled


# Canonical aliases
ProfileCompiler = ProfileCompiler2
Profile_Compiler_2 = ProfileCompiler2
