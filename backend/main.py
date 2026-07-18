"""FastAPI server for the Mars Agentic Colony prototype.

The simulation remains deterministic where it matters: actions, buildings, and
resource updates are calculated locally. GPT is used only for agent proposals,
weather narration, and Mission Control explanations, so the demo is playable
without an API key.
"""

from __future__ import annotations

import json
import os
import random
from collections import Counter
from enum import Enum
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


GRID_SIZE = 6
MAX_RESOURCE = 100.0
ROOT_DIR = Path(__file__).resolve().parent.parent
MAP_RNG = random.Random(2026)
EVENT_RNG = random.Random(73)


class WeatherType(str, Enum):
    clear = "clear"
    dust_storm = "dust_storm"
    night_freeze = "night_freeze"
    solar_flare = "solar_flare"


class BuildingType(str, Enum):
    none = "none"
    oxygen_dome = "oxygen_dome"
    habitat = "habitat"
    solar_array = "solar_array"
    greenhouse = "greenhouse"


class ColonyState(BaseModel):
    oxygen: float = 58.0
    energy: float = 62.0
    population: int = 8
    happiness: float = 68.0
    risk: float = 22.0
    turn: int = 1


class WeatherState(BaseModel):
    type: WeatherType
    description: str
    oxygen_modifier: float
    energy_modifier: float
    risk_modifier: float


class GridTile(BaseModel):
    x: int
    y: int
    terrain: str
    building: BuildingType = BuildingType.none
    discovered: bool = False
    rock_samples: int = 0
    ice_found: bool = False
    mineral_rich: bool = False


class Rover(BaseModel):
    x: int = 2
    y: int = 2
    status: str = "idle"


class AgentProfile(BaseModel):
    name: str
    doctrine: str
    last_action: Optional[str] = None


class ActionSuggestion(BaseModel):
    actor: str
    type: str
    building: Optional[BuildingType] = None
    x: Optional[int] = None
    y: Optional[int] = None
    reason: str
    impact_summary: Optional[str] = None


class TurnRequest(BaseModel):
    accepted_actions: list[ActionSuggestion] = Field(default_factory=list)


class ExplainRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)


class GameResponse(BaseModel):
    colony: ColonyState
    weather: WeatherState
    grid: list[GridTile]
    rover: Rover
    agents: list[AgentProfile]
    suggestions: list[ActionSuggestion]
    turn_log: list[str] = Field(default_factory=list)
    turn_events: list[str] = Field(default_factory=list)


WEATHER_LIBRARY: dict[WeatherType, tuple[str, float, float, float]] = {
    WeatherType.clear: ("Clear skies improve solar collection and give the rover a clean scanning window.", 1.0, 1.15, -2.0),
    WeatherType.dust_storm: ("A dust storm crosses the sector, cutting solar output and obscuring the rover's view.", 0.96, 0.45, 9.0),
    WeatherType.night_freeze: ("An extreme cold night raises heater demand and stresses rover life-support systems.", 0.93, 0.72, 6.0),
    WeatherType.solar_flare: ("A solar flare disrupts rover electronics; nonessential instruments enter safe mode.", 0.98, 0.82, 12.0),
}

AGENT_SEEDS = [
    ("Navigation AI", "Prioritizes safe routes into unmapped terrain and high-value exploration targets."),
    ("Geology AI", "Prioritizes scanning surface features, collecting samples, and identifying ice or mineral veins."),
    ("Power AI", "Prioritizes energy reserves, solar collection, and low-load operations."),
    ("Safety AI", "Prioritizes rover health, crew protection, and conservative operations during hazards."),
]


def clamp(value: float, lower: float = 0, upper: float = MAX_RESOURCE) -> float:
    return round(max(lower, min(upper, value)), 1)


def weather_for(kind: WeatherType) -> WeatherState:
    description, oxygen, energy, risk = WEATHER_LIBRARY[kind]
    return WeatherState(type=kind, description=description, oxygen_modifier=oxygen, energy_modifier=energy, risk_modifier=risk)


def fresh_game() -> GameResponse:
    """Create an operational map with a rover, deployed modules, and hidden terrain."""
    global MAP_RNG, EVENT_RNG
    # Separate seeded streams keep reset demos repeatable without coupling map
    # generation to command-failure rolls.
    MAP_RNG = random.Random(2026)
    EVENT_RNG = random.Random(73)
    terrain_choices = ["plain"] * 18 + ["rock"] * 9 + ["ice"] * 5 + ["mineral"] * 4
    MAP_RNG.shuffle(terrain_choices)
    grid = [GridTile(x=x, y=y, terrain=terrain_choices[y * GRID_SIZE + x]) for y in range(GRID_SIZE) for x in range(GRID_SIZE)]
    # Early exploration has reliable, visible payoffs for a short live demo.
    tile_at(grid, 0, 0).terrain = "rock"
    tile_at(grid, 0, 1).terrain = "ice"
    tile_at(grid, 5, 5).terrain = "mineral"
    for tile in grid:
        if abs(tile.x - 2) <= 1 and abs(tile.y - 2) <= 1:
            tile.discovered = True
    landing = tile_at(grid, 2, 2)
    landing.building = BuildingType.habitat
    tile_at(grid, 3, 2).building = BuildingType.solar_array
    agents = [AgentProfile(name=name, doctrine=doctrine) for name, doctrine in AGENT_SEEDS]
    response = GameResponse(
        colony=ColonyState(), weather=weather_for(WeatherType.clear), grid=grid,
        rover=Rover(), agents=agents, suggestions=[],
        turn_log=["Rover systems online. Awaiting the commander's first exploration queue."],
        turn_events=[],
    )
    response.suggestions = generate_all_suggestions(response)
    return response


def tile_at(grid: list[GridTile], x: int, y: int) -> Optional[GridTile]:
    return next((tile for tile in grid if tile.x == x and tile.y == y), None)


def building_summary(grid: list[GridTile]) -> dict[str, int]:
    counts = Counter(tile.building.value for tile in grid if tile.building != BuildingType.none)
    return dict(counts)


def nearby_resources(grid: list[GridTile], rover: Rover) -> list[dict[str, object]]:
    return [
        {"terrain": tile.terrain, "x": tile.x, "y": tile.y}
        for tile in grid
        if tile.discovered and tile.terrain in {"ice", "mineral"} and abs(tile.x - rover.x) + abs(tile.y - rover.y) <= 3
    ]


def fallback_suggestion(game: GameResponse, agent: AgentProfile) -> ActionSuggestion:
    """Safe local subsystem commands make the prototype playable without GPT."""
    empty = next((t for t in game.grid if t.discovered and t.building == BuildingType.none), tile_at(game.grid, 1, 1))
    if agent.name == "Navigation AI":
        target = next((t for t in game.grid if not t.discovered), empty)
        return ActionSuggestion(actor=agent.name, type="move_rover", x=target.x, y=target.y, reason="Unmapped terrain may contain ice deposits or mineral veins.", impact_summary="Drive and reveal the destination.")
    if agent.name == "Geology AI":
        target = next((t for t in reversed(game.grid) if not t.discovered), empty)
        return ActionSuggestion(actor=agent.name, type="scan", x=target.x, y=target.y, reason="A long-range scan can classify an unknown surface feature before driving.", impact_summary="Reveal and analyze the target tile.")
    if agent.name == "Power AI":
        return ActionSuggestion(actor=agent.name, type="build", building=BuildingType.solar_array, x=empty.x, y=empty.y, reason="Deploying a solar mast protects the energy margin for exploration.", impact_summary="Raises energy generation.")
    return ActionSuggestion(actor=agent.name, type="adjust_policy", reason="Hazards warrant a conservative drive and thermal-protection profile.", impact_summary="Reduces operational risk.")


def call_openai_json(instructions: str, payload: dict) -> Optional[object]:
    """Optional OpenAI Responses API helper. Replace model name in .env if needed.

    TODO: This is intentionally isolated so you can add structured-output schema
    settings or observability without touching the deterministic game engine.
    """
    if not os.getenv("OPENAI_API_KEY"):
        return None
    try:
        from openai import OpenAI

        client = OpenAI()
        response = client.responses.create(
            model=os.getenv("OPENAI_MODEL", "gpt-5.6-terra"),
            instructions=instructions,
            input=json.dumps(payload),
        )
        return json.loads(response.output_text)
    except Exception as exc:  # Demo must never stop because an optional AI call failed.
        print(f"OpenAI fallback engaged: {exc}")
        return None


def suggest_actions_with_gpt56(colony_state: ColonyState, weather_state: WeatherState, grid: list[GridTile], rover: Rover, agent_profile: AgentProfile) -> list[ActionSuggestion]:
    """Ask one faction for 1-2 constrained JSON actions; return safe fallback on failure."""
    payload = {
        "rover_systems": colony_state.model_dump(), "weather": weather_state.model_dump(mode="json"),
        "deployed_modules": building_summary(grid), "rover": rover.model_dump(), "nearby_resources": nearby_resources(grid, rover),
        "agent": agent_profile.model_dump(), "grid_size": GRID_SIZE,
        "allowed_actions": ["build", "move_rover", "scan", "adjust_policy"],
        "allowed_buildings": [item.value for item in BuildingType if item != BuildingType.none],
    }
    raw = call_openai_json(
        "You are a Mars rover AI subsystem. Return ONLY a JSON array with one or two concise rover commands. "
        "Each item must have type, building (or null), x (or null), y (or null), reason, and impact_summary. "
        "Coordinates must be integers 0-5. Make practical, concise suggestions.", payload)
    suggestions: list[ActionSuggestion] = []
    if isinstance(raw, list):
        for item in raw[:2]:
            try:
                suggestion = ActionSuggestion(actor=agent_profile.name, **item)
                if suggestion.type in {"build", "move_rover", "scan", "adjust_policy"} and (suggestion.x is None or 0 <= suggestion.x < GRID_SIZE) and (suggestion.y is None or 0 <= suggestion.y < GRID_SIZE):
                    suggestions.append(suggestion)
            except (TypeError, ValueError):
                continue
    return suggestions


def generate_weather_event_with_gpt56(current_weather: WeatherState, upcoming_turn: int) -> WeatherState:
    """Keep modifiers deterministic while optionally letting GPT write the event description."""
    # A dependable opening arc: clear exploration, then a storm and freeze.
    demo_weather = {2: WeatherType.clear, 3: WeatherType.dust_storm, 4: WeatherType.night_freeze, 5: WeatherType.clear}
    kind = demo_weather.get(upcoming_turn) or EVENT_RNG.choices(list(WeatherType), weights=[45, 25, 20, 10], k=1)[0]
    weather = weather_for(kind)
    raw = call_openai_json("Return ONLY JSON: {\"description\": \"one short Mars weather sentence\"}.", {"current_weather": current_weather.model_dump(mode="json"), "next_type": kind.value})
    if isinstance(raw, dict) and isinstance(raw.get("description"), str):
        weather.description = raw["description"][:220]
    return weather


def explain_state_with_gpt56(
    colony_state: ColonyState, weather_state: WeatherState, grid: list[GridTile], turn_log: list[str], question: str
) -> str:
    """Answer a commander's actual question with compact live rover telemetry."""
    discoveries = {
        "rock_samples": sum(tile.rock_samples for tile in grid),
        "ice_sites": sum(tile.ice_found for tile in grid),
        "mineral_veins": sum(tile.mineral_rich for tile in grid),
        "mapped_tiles": sum(tile.discovered for tile in grid),
    }
    prompt_state = {
        "weather": {"type": weather_state.type.value, "description": weather_state.description},
        "telemetry": {
            "life_support": colony_state.oxygen,
            "energy": colony_state.energy,
            "systems_health": colony_state.population,
            "mission_confidence": colony_state.happiness,
            "risk": colony_state.risk,
        },
        "discoveries": discoveries,
        "last_event": turn_log[-1] if turn_log else "No recent event.",
        "commander_question": question,
    }
    raw = call_openai_json(
        "You are Deep Space Mission Control for a Mars rover. Use the provided live telemetry and answer the "
        "commander_question directly in 1-3 clear, practical sentences. Mention relevant state when useful. "
        "Return ONLY JSON: {\"explanation\": \"...\"}.", prompt_state)
    if isinstance(raw, dict) and isinstance(raw.get("explanation"), str):
        return raw["explanation"][:600]
    question_excerpt = " ".join(question.strip().split())[:140]
    prefix = f"Regarding “{question_excerpt}”: "
    if colony_state.happiness < 50:
        return prefix + "mission confidence is low because rover systems are operating under pressure. Prioritize a safe scan or conservative profile before pushing into hazardous terrain."
    if colony_state.energy < 35:
        return prefix + "energy is the immediate constraint. Dust and cold reduce solar collection, so deploy a solar mast or limit drive operations until the next clear window."
    return prefix + f"the rover is stable but exposed to {weather_state.type.value.replace('_', ' ')} conditions. The last event was: {prompt_state['last_event']} Preserve life support and energy while selecting the next high-value scan or drive target."


def generate_all_suggestions(game: GameResponse) -> list[ActionSuggestion]:
    proposals: list[ActionSuggestion] = []
    for agent in game.agents:
        generated = suggest_actions_with_gpt56(game.colony, game.weather, game.grid, game.rover, agent)
        proposals.extend(generated or [fallback_suggestion(game, agent)])
    return proposals


def add_event(game: GameResponse, message: str) -> None:
    """Store a player-readable event in this Sol and in the recent mission log."""
    game.turn_events.append(message)
    game.turn_log.append(message)


def record_discovery(game: GameResponse, tile: GridTile) -> tuple[bool, str]:
    """Reveal a tile once and return its rover-relevant outcome for the event feed."""
    if tile.discovered:
        return False, f"known {tile.terrain} terrain"
    tile.discovered = True
    if tile.terrain == "rock":
        tile.rock_samples += 1
        game.colony.happiness += 1
        return True, "rock field; basalt samples collected"
    elif tile.terrain == "ice":
        tile.ice_found = True
        game.colony.oxygen += 3
        game.colony.risk -= 2
        return True, "ice deposit; subsurface water detected"
    elif tile.terrain == "mineral":
        tile.mineral_rich = True
        game.colony.energy += 4
        return True, "mineral vein; high-grade signal identified"
    return True, "empty regolith mapped"


def rover_command_failed(game: GameResponse) -> bool:
    """Seeded, bounded failure chance: harsh weather makes exploration less reliable."""
    weather_base = {WeatherType.dust_storm: 0.12, WeatherType.night_freeze: 0.09}
    if game.weather.type not in weather_base:
        return EVENT_RNG.random() < 0.01
    chance = min(0.34, weather_base[game.weather.type] + game.colony.risk * 0.003)
    return EVENT_RNG.random() < chance


def apply_action(game: GameResponse, action: ActionSuggestion) -> None:
    """Apply only allowed rover commands. Invalid client input simply has no effect."""
    if action.type == "build" and action.building and action.x is not None and action.y is not None:
        tile = tile_at(game.grid, action.x, action.y)
        if tile and tile.discovered and tile.building == BuildingType.none:
            tile.building = action.building
            if action.building == BuildingType.oxygen_dome:
                game.colony.oxygen += 10; game.colony.energy -= 4; game.colony.risk -= 3
            elif action.building == BuildingType.habitat:
                game.colony.population += 2; game.colony.happiness += 6; game.colony.oxygen -= 3
            elif action.building == BuildingType.solar_array:
                game.colony.energy += 12
            elif action.building == BuildingType.greenhouse:
                game.colony.oxygen += 4; game.colony.happiness += 5
            module_name = {
                BuildingType.oxygen_dome: "life-support canister",
                BuildingType.habitat: "sensor mast",
                BuildingType.solar_array: "solar mast",
                BuildingType.greenhouse: "thermal biofilter",
            }[action.building]
            add_event(game, f"{action.actor} deployed {module_name} at ({tile.x},{tile.y}). Success.")
    elif action.type == "move_rover" and action.x is not None and action.y is not None:
        if 0 <= action.x < GRID_SIZE and 0 <= action.y < GRID_SIZE:
            if rover_command_failed(game):
                game.colony.risk += 3
                game.colony.population = max(1, game.colony.population - 1)
                add_event(game, f"{action.actor} aborted drive to ({action.x},{action.y}) due to {game.weather.type.value.replace('_', ' ')} risk. Systems health reduced slightly.")
                return
            game.rover.x, game.rover.y, game.rover.status = action.x, action.y, "exploring"
            tile = tile_at(game.grid, action.x, action.y)
            new_discovery, outcome = record_discovery(game, tile)
            for neighbor in game.grid:
                if abs(neighbor.x - action.x) <= 1 and abs(neighbor.y - action.y) <= 1:
                    neighbor.discovered = True
            game.colony.energy -= 2
            outcome_text = f"Sector revealed: {outcome}." if new_discovery else f"Outcome: {outcome}."
            add_event(game, f"{action.actor} drove to ({tile.x},{tile.y}). {outcome_text}")
    elif action.type == "scan" and action.x is not None and action.y is not None:
        tile = tile_at(game.grid, action.x, action.y)
        if tile:
            if rover_command_failed(game):
                game.colony.risk += 2
                add_event(game, f"{action.actor} scan at ({tile.x},{tile.y}) returned low-confidence data due to {game.weather.type.value.replace('_', ' ')}.")
                return
            was_undiscovered, outcome = record_discovery(game, tile)
            game.colony.energy -= 1
            discovery_text = f"Discovery: {outcome}." if was_undiscovered else f"Outcome: {outcome}."
            add_event(game, f"{action.actor} scanned ({tile.x},{tile.y}). {discovery_text}")
    elif action.type == "adjust_policy":
        game.colony.energy -= 1; game.colony.risk -= 4
        add_event(game, f"{action.actor} enabled conservative drive and thermal-protection profile. Risk reduced.")
    profile = next((agent for agent in game.agents if agent.name == action.actor), None)
    if profile:
        profile.last_action = f"{action.type}: {action.building or 'rover command'}"


def apply_upkeep(game: GameResponse) -> None:
    counts = building_summary(game.grid)
    population_use = game.colony.population * 0.65
    oxygen_gain = counts.get("oxygen_dome", 0) * 3.0 + counts.get("greenhouse", 0) * 1.5
    energy_gain = counts.get("solar_array", 0) * 5.0
    game.colony.oxygen = clamp((game.colony.oxygen + oxygen_gain - population_use) * game.weather.oxygen_modifier)
    game.colony.energy = clamp((game.colony.energy + energy_gain - 6.0) * game.weather.energy_modifier)
    dust_exposure = counts.get("solar_array", 0) * 1.0 if game.weather.type == WeatherType.dust_storm else 0
    game.colony.risk = clamp(game.colony.risk + game.weather.risk_modifier + dust_exposure - counts.get("oxygen_dome", 0) * 0.5)
    morale_change = 1 if game.colony.oxygen > 35 and game.colony.energy > 35 else -5
    game.colony.happiness = clamp(game.colony.happiness + morale_change - max(0, game.colony.risk - 65) * 0.05)
    game.rover.status = "idle"

app = FastAPI(title="Mars Rover Agentic Explorer")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

GAME = fresh_game()


@app.get("/state", response_model=GameResponse)
def get_state() -> GameResponse:
    return GAME


@app.post("/next_turn", response_model=GameResponse)
def next_turn(request: TurnRequest) -> GameResponse:
    global GAME
    # Apply up to four accepted subsystem actions for this Sol.
    for action in request.accepted_actions[:4]:  # One decision per faction keeps each turn legible.
        apply_action(GAME, action)

    # Keep only the last few log lines so the UI feed stays compact.
    GAME.turn_log = GAME.turn_log[-6:]

    # Apply environmental + upkeep effects for this Sol.
    apply_upkeep(GAME)

    # Advance weather, optionally using GPT‑5.6 Terra to narrate the event.
    GAME.weather = generate_weather_event_with_gpt56(GAME.weather, GAME.colony.turn + 1)

    # Advance the mission counter and regenerate AI subsystem proposals.
    GAME.colony.turn += 1
    GAME.suggestions = generate_all_suggestions(GAME)

    return GAME


@app.post("/explain")
def explain(request: ExplainRequest) -> dict[str, str]:
    return {
        "explanation": explain_state_with_gpt56(
            GAME.colony,
            GAME.weather,
            GAME.grid,
            GAME.turn_log,
            request.question,
        )
    }


@app.post("/reset", response_model=GameResponse)
def reset() -> GameResponse:
    global GAME
    GAME = fresh_game()
    return GAME


# Mount static files last: a root mount would otherwise capture /state and the
# other API routes before FastAPI gets a chance to match them.
app.mount("/", StaticFiles(directory=ROOT_DIR / "frontend", html=True), name="frontend")


# Mount static files last: a root mount would otherwise capture /state and the
# other API routes before FastAPI gets a chance to match them.
app.mount("/", StaticFiles(directory=ROOT_DIR / "frontend", html=True), name="frontend")
