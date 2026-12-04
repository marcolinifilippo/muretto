"""Everything the report says in words, per language. ``it`` is the reference.

A missing key in another language falls back to ``it``, so a half-translated language
still renders. Keys are checked by a test: ``en`` must not have a key ``it`` lacks.
"""

from __future__ import annotations

TEXTS: dict[str, dict[str, str]] = {
    "it": {
        "title": "Report di sessione",
        "partial_banner": (
            "Report parziale: la sessione non si è conclusa (programma fermato o "
            "gioco chiuso prima della fine). Mostra tutto quello che è stato registrato."
        ),
        "skipped_banner": "{n} righe dei dati erano danneggiate e sono state ignorate.",
        "unknown": "n.d.",
        "no_data": "Dati insufficienti per questa sezione.",
        # session types
        "session_race": "Gara",
        "session_qualifying": "Qualifica",
        "session_sprint": "Sprint",
        "session_practice": "Prove libere",
        "session_time_trial": "Prova a tempo",
        "session_unknown": "Sessione",
        # summary
        "h_summary": "Risultato",
        "debrief": "Il resoconto dell'ingegnere",
        "stat_position": "Posizione finale",
        "stat_from_grid": "partito {grid}º",
        "stat_gained": "{n:+d} posizioni",
        "stat_laps": "Giri completati",
        "stat_best_lap": "Miglior giro",
        "stat_fastest": "Giro più veloce della sessione",
        "stat_stops": "Soste",
        "stat_penalties": "Penalità",
        "stat_penalty_events": "{n} richiami o penalità",
        "stat_collisions": "Contatti",
        "classification": "Classifica",
        "col_pos": "Pos",
        "col_driver": "Pilota",
        "col_team": "Team",
        "col_grid": "Griglia",
        "col_best": "Miglior giro",
        "col_stops": "Soste",
        "col_status": "Esito",
        "classification_note": "Ultimo stato noto di ogni vettura.",
        # lap times
        "h_laps": "Tempi sul giro",
        "laps_intro": (
            "Più in basso è più veloce. I giri con sosta, safety car o molto lenti "
            "sono segnati vuoti e non contano per il ritmo."
        ),
        "legend_pit": "giro con sosta",
        "legend_sc": "safety car o virtual safety car",
        "legend_slow": "giro fuori scala o non valutato",
        "lap_table": "Tabella dei giri",
        "col_lap": "Giro",
        "col_time": "Tempo",
        "col_tyre": "Gomme",
        "col_notes": "Note",
        "note_pit": "sosta",
        "note_sc": "safety car",
        "note_vsc": "virtual safety car",
        # positions
        "h_positions": "Posizione giro per giro",
        "positions_intro": "In evidenza il pilota, in grigio gli altri.",
        # stints
        "h_stints": "Tratti e degrado",
        "stints_intro": (
            "L'usura è quella della ruota più consumata. La tendenza del tempo include "
            "il vantaggio della benzina che cala, quindi sottostima il degrado vero: "
            "guarda l'usura per giro."
        ),
        "col_stint": "Tratto",
        "col_compound": "Mescola",
        "col_laps": "Giri",
        "col_avg": "Media (giri puliti)",
        "col_wear": "Usura",
        "col_wear_lap": "Usura per giro",
        "col_trend": "Tendenza tempo",
        "unit_pct_lap": "{v:.1f} % a giro",
        "unit_ms_lap": "{v:+.0f} ms a giro",
        # sectors
        "h_sectors": "Settori: dove si perde tempo",
        "sectors_intro": (
            "Il confronto è con i tuoi migliori settori puliti di questa sessione, "
            "non con un riferimento esterno."
        ),
        "few_laps_note": (
            "Solo {n} giri puliti: il confronto è poco affidabile, e se cambiano gomme o "
            "meteo i tempi non sono confrontabili."
        ),
        "col_sector": "Settore",
        "col_ref": "Riferimento",
        "col_avg_loss": "Perdita media",
        "col_total_loss": "Perdita totale",
        "col_worst": "Giro peggiore",
        "sector_n": "S{n}",
        "worst_fmt": "giro {lap} ({loss})",
        "sector_by_lap": "Tempo perso per giro, diviso per settore",
        # strategy
        "h_strategy": "Strategia: fatta e suggerita",
        "strategy_done": "Soste fatte",
        "strategy_suggested": "Soste suggerite dall'ingegnere",
        "no_stops": "Nessuna sosta: gara con un solo treno di gomme.",
        "no_suggestions": (
            "L'ingegnere non ha registrato suggerimenti di sosta, quindi il confronto "
            "non è disponibile."
        ),
        "col_stop_lap": "Giro",
        "col_change": "Cambio",
        "col_plan": "Rispetto al piano",
        "plan_called": "chiamata dall'ingegnere",
        "plan_followed": "come da piano",
        "plan_earlier": "{n} giri prima del piano",
        "plan_later": "{n} giri dopo il piano",
        "plan_unplanned": "non prevista dal piano",
        "plan_unknown": "nessun piano registrato",
        "under_sc": "sotto safety car",
        "col_said_at": "Detto al giro",
        "col_event": "Evento",
        "col_planned_lap": "Giro previsto",
        # radio
        "h_radio": "Messaggi dell'ingegnere",
        "radio_count": "{spoken} messaggi pronunciati su {events} eventi generati.",
        "no_radio": "Nessun messaggio registrato: l'ingegnere non era attivo?",
        "col_when": "Quando",
        "col_message": "Messaggio",
        "col_priority": "Priorità",
        "prio_CRITICAL": "critica",
        "prio_HIGH": "alta",
        "prio_NORMAL": "normale",
        "prio_LOW": "bassa",
        "footer": "Generato da muretto. Il file è autonomo: si apre senza internet.",
        "compound_soft": "Morbida",
        "compound_medium": "Media",
        "compound_hard": "Dura",
        "compound_intermediate": "Intermedia",
        "compound_wet": "Pioggia",
        "date_format": "%d/%m/%Y %H:%M",
        # chart accessibility
        "alt_laps": "Grafico dei tempi sul giro",
        "alt_positions": "Grafico della posizione giro per giro",
        "alt_stints": "Grafico dei tratti di gara",
        "alt_sectors": "Grafico del tempo perso per settore",
    },
    "en": {
        "title": "Session report",
        "partial_banner": (
            "Partial report: the session did not finish (program stopped or game closed "
            "early). It shows everything that was recorded."
        ),
        "skipped_banner": "{n} lines of data were damaged and have been ignored.",
        "unknown": "n/a",
        "no_data": "Not enough data for this section.",
        "session_race": "Race",
        "session_qualifying": "Qualifying",
        "session_sprint": "Sprint",
        "session_practice": "Practice",
        "session_time_trial": "Time trial",
        "session_unknown": "Session",
        "h_summary": "Result",
        "debrief": "The engineer's debrief",
        "stat_position": "Final position",
        "stat_from_grid": "started P{grid}",
        "stat_gained": "{n:+d} places",
        "stat_laps": "Laps completed",
        "stat_best_lap": "Best lap",
        "stat_fastest": "Fastest lap of the session",
        "stat_stops": "Pit stops",
        "stat_penalties": "Penalties",
        "stat_penalty_events": "{n} warnings or penalties",
        "stat_collisions": "Collisions",
        "classification": "Classification",
        "col_pos": "Pos",
        "col_driver": "Driver",
        "col_team": "Team",
        "col_grid": "Grid",
        "col_best": "Best lap",
        "col_stops": "Stops",
        "col_status": "Status",
        "classification_note": "Last known state of each car.",
        "h_laps": "Lap times",
        "laps_intro": (
            "Lower is faster. Laps with a stop, a safety car or very slow are drawn "
            "hollow and do not count for pace."
        ),
        "legend_pit": "pit lap",
        "legend_sc": "safety car or virtual safety car",
        "legend_slow": "lap off the scale or not rated",
        "lap_table": "Lap table",
        "col_lap": "Lap",
        "col_time": "Time",
        "col_tyre": "Tyres",
        "col_notes": "Notes",
        "note_pit": "pit",
        "note_sc": "safety car",
        "note_vsc": "virtual safety car",
        "h_positions": "Position lap by lap",
        "positions_intro": "The driver is highlighted, the others are grey.",
        "h_stints": "Stints and degradation",
        "stints_intro": (
            "Wear is that of the most worn wheel. The lap time trend includes the gain "
            "from burning fuel, so it understates the real degradation: look at wear per lap."
        ),
        "col_stint": "Stint",
        "col_compound": "Compound",
        "col_laps": "Laps",
        "col_avg": "Average (clean laps)",
        "col_wear": "Wear",
        "col_wear_lap": "Wear per lap",
        "col_trend": "Time trend",
        "unit_pct_lap": "{v:.1f} % per lap",
        "unit_ms_lap": "{v:+.0f} ms per lap",
        "h_sectors": "Sectors: where time is lost",
        "sectors_intro": (
            "The comparison is with your own best clean sectors of this session, not "
            "with an outside reference."
        ),
        "few_laps_note": (
            "Only {n} clean laps: the comparison is unreliable, and if tyres or weather "
            "changed the times cannot be compared."
        ),
        "col_sector": "Sector",
        "col_ref": "Reference",
        "col_avg_loss": "Average loss",
        "col_total_loss": "Total loss",
        "col_worst": "Worst lap",
        "sector_n": "S{n}",
        "worst_fmt": "lap {lap} ({loss})",
        "sector_by_lap": "Time lost per lap, split by sector",
        "h_strategy": "Strategy: done and suggested",
        "strategy_done": "Stops made",
        "strategy_suggested": "Stops suggested by the engineer",
        "no_stops": "No stops: the race was run on one set of tyres.",
        "no_suggestions": (
            "The engineer recorded no pit suggestions, so the comparison is not available."
        ),
        "col_stop_lap": "Lap",
        "col_change": "Change",
        "col_plan": "Against the plan",
        "plan_called": "called by the engineer",
        "plan_followed": "as planned",
        "plan_earlier": "{n} laps before the plan",
        "plan_later": "{n} laps after the plan",
        "plan_unplanned": "not in the plan",
        "plan_unknown": "no plan on record",
        "under_sc": "under safety car",
        "col_said_at": "Said on lap",
        "col_event": "Event",
        "col_planned_lap": "Planned lap",
        "h_radio": "Engineer messages",
        "radio_count": "{spoken} messages spoken out of {events} events generated.",
        "no_radio": "No message recorded: was the engineer running?",
        "col_when": "When",
        "col_message": "Message",
        "col_priority": "Priority",
        "prio_CRITICAL": "critical",
        "prio_HIGH": "high",
        "prio_NORMAL": "normal",
        "prio_LOW": "low",
        "footer": "Generated by muretto. The file is self-contained: it opens without internet.",
        "compound_soft": "Soft",
        "compound_medium": "Medium",
        "compound_hard": "Hard",
        "compound_intermediate": "Intermediate",
        "compound_wet": "Wet",
        "date_format": "%Y-%m-%d %H:%M",
        "alt_laps": "Lap time chart",
        "alt_positions": "Position lap by lap chart",
        "alt_stints": "Race stints chart",
        "alt_sectors": "Time lost per sector chart",
    },
}

LANGUAGES = tuple(TEXTS)


def text(lang: str, key: str, **values: object) -> str:
    """The text for ``key`` in ``lang`` (falling back to Italian), with ``values`` filled in."""
    template = TEXTS.get(lang, TEXTS["it"]).get(key) or TEXTS["it"][key]
    return template.format(**values) if values else template


def format_time(ms: float | None) -> str | None:
    """``82345`` becomes ``1:22.345``; ``None`` stays ``None``."""
    if ms is None:
        return None
    total = round(ms)
    minutes, rest = divmod(total, 60_000)
    return f"{minutes}:{rest // 1000:02d}.{rest % 1000:03d}"


def format_sector(ms: float | None) -> str | None:
    """``27009`` becomes ``27.009``: a sector time is under a minute, so no minutes."""
    if ms is None:
        return None
    return f"{ms / 1000:.3f}" if ms < 60_000 else format_time(ms)


def format_delta(ms: float | None) -> str | None:
    """``+0.345`` seconds for a loss in milliseconds."""
    if ms is None:
        return None
    return f"{ms / 1000:+.3f} s"
