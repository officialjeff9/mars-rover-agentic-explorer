let game = null;
let mapFeedback = { changedTiles: new Set(), eventLines: [] };
let roverMotion = null;
let executedActors = new Set();
const terrainIcons = { plain: "·", rock: "●", ice: "❄", mineral: "◆" };
const weatherIcons = { clear: "☀", dust_storm: "≋", night_freeze: "❄", solar_flare: "☄" };
const moduleLabels = { habitat: "sensor mast", oxygen_dome: "life-support canister", solar_array: "solar mast", greenhouse: "thermal biofilter" };

async function api(path, options = {}) {
  const url = path.startsWith('http') ? path : `http://127.0.0.1:8000${path}`;
  const response = await fetch(url, { headers: { "Content-Type": "application/json" }, ...options });
  if (!response.ok) throw new Error(`Request failed: ${response.status}`);
  return response.json();
}
function fmt(value) { return Number(value).toFixed(0); }
function commandText(suggestion) {
  if (suggestion.type === 'move_rover') return `Drive to (${suggestion.x},${suggestion.y})`;
  if (suggestion.type === 'scan') return `Scan sector (${suggestion.x},${suggestion.y})`;
  if (suggestion.type === 'build') return `Deploy ${moduleLabels[suggestion.building] || 'rover module'}${suggestion.x != null ? ` at (${suggestion.x},${suggestion.y})` : ''}`;
  return 'Enable conservative safety profile';
}
function featureName(tile) { return ({ plain: 'empty regolith', rock: 'rock field', ice: 'ice deposit', mineral: 'mineral vein' })[tile.terrain] || tile.terrain; }
function roverSvg() { return '<svg viewBox="0 0 120 78" aria-hidden="true"><path d="M34 45h49l8 12H25l9-12Zm13-23h25l7 22H40l7-22Zm9-12h8v12h-8zM34 58a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm48 0a8 8 0 1 0 0 0 0-16Z"/><path d="M19 41h21M79 37h20M88 18h20" class="rover-arm"/></svg>'; }
function tileKey(x, y) { return `${x},${y}`; }
function discoverySummary(tile) {
  if (tile.rock_samples) return 'basalt samples collected';
  if (tile.ice_found) return 'subsurface ice detected';
  if (tile.mineral_rich) return 'mineral vein identified';
  return 'regolith mapped';
}
function commandResults(before, after, commands) {
  const beforeTiles = new Map(before.grid.map(tile => [tileKey(tile.x, tile.y), tile]));
  const afterTiles = new Map(after.grid.map(tile => [tileKey(tile.x, tile.y), tile]));
  const changedTiles = new Set();
  const eventLines = [];
  for (const command of commands) {
    if (command.x == null || command.y == null) continue;
    const key = tileKey(command.x, command.y); const oldTile = beforeTiles.get(key); const newTile = afterTiles.get(key);
    const revealed = oldTile && newTile && !oldTile.discovered && newTile.discovered;
    const deployed = command.type === 'build' && oldTile && newTile && oldTile.building !== newTile.building;
    if (!revealed && !deployed) continue;
    changedTiles.add(key);
    if (command.type === 'move_rover') eventLines.push(`${command.actor} drove to (${command.x},${command.y}).`);
    else if (command.type === 'scan') eventLines.push(`${command.actor} scanned (${command.x},${command.y}): ${discoverySummary(newTile)}.`);
    else if (command.type === 'build') eventLines.push(`${command.actor} deployed ${moduleLabels[command.building] || 'a rover module'} at (${command.x},${command.y}).`);
  }
  return { changedTiles, eventLines };
}
function render() {
  const c = game.colony;
  document.body.dataset.weather = game.weather.type;
  document.querySelector('#weatherIcon').textContent = weatherIcons[game.weather.type] || '◌';
  document.querySelector('#weatherName').textContent = game.weather.type.replaceAll('_', ' ').replace(/\b\w/g, x => x.toUpperCase());
  document.querySelector('#weatherDescription').textContent = game.weather.description;
  document.querySelector('#turnLabel').textContent = `SOL ${String(c.turn).padStart(3, '0')}`;
  document.querySelector('#stats').innerHTML = [
    ['Life support', `${fmt(c.oxygen)}%`, 'life-support'], ['Energy', `${fmt(c.energy)}%`, 'energy'], ['Systems health', `${c.population}/10`, 'systems-health'], ['Mission confidence', `${fmt(c.happiness)}%`, 'confidence'], ['Risk', `${fmt(c.risk)}%`, 'risk']
  ].map(([label, value, kind]) => `<div class="stat ${kind}"><span class="stat-label">${label}</span><span class="stat-value">${value}</span></div>`).join('');
  const rockSamples = game.grid.reduce((total, tile) => total + tile.rock_samples, 0);
  const iceSites = game.grid.filter(tile => tile.ice_found).length;
  const mineralVeins = game.grid.filter(tile => tile.mineral_rich).length;
  document.querySelector('#discoveries').innerHTML = `<strong>DISCOVERIES</strong><span>● ${rockSamples} samples</span><span>❄ ${iceSites} ice sites</span><span>◆ ${mineralVeins} veins</span><small>● = rock samples · ❄ = ice site · ◆ = mineral vein</small>`;
  const events = mapFeedback.eventLines.length ? mapFeedback.eventLines : [game.turn_log?.at(-1) || 'No telemetry received.'];
  document.querySelector('#turnLog').innerHTML = `<span>LAST EVENT //</span>${events.map(event => `<b>${event}</b>`).join('')}`;
  document.querySelector('#grid').innerHTML = game.grid.map(tile => {
    const discovered = tile.discovered;
    const rover = game.rover.x === tile.x && game.rover.y === tile.y ? `<span class="rover" aria-label="Rover position">${roverSvg()}</span>` : '';
    const module = tile.building !== 'none' ? `<span class="module-dot" aria-label="${moduleLabels[tile.building]}">▤</span>` : '';
    const tileClass = discovered ? `${tile.terrain} building-${tile.building}` : 'undiscovered';
    const label = discovered ? `${featureName(tile)}${tile.building !== 'none' ? `, ${moduleLabels[tile.building]}` : ''} at ${tile.x}, ${tile.y}` : `unknown surface at ${tile.x}, ${tile.y}`;
    const changed = mapFeedback.changedTiles.has(tileKey(tile.x, tile.y)) ? ' newly-discovered' : '';
    const departed = roverMotion && roverMotion.from.x === tile.x && roverMotion.from.y === tile.y ? ' rover-departed' : '';
    const arrived = roverMotion && roverMotion.to.x === tile.x && roverMotion.to.y === tile.y ? ' rover-arrived' : '';
    return `<div class="tile ${tileClass}${changed}${departed}${arrived}" data-x="${tile.x}" data-y="${tile.y}" aria-label="${label}"><span class="coords">${tile.x},${tile.y}</span><span class="terrain-icon">${discovered ? terrainIcons[tile.terrain] : '?'}</span>${module}${rover}</div>`;
  }).join('');
  document.querySelector('#suggestions').innerHTML = game.suggestions.map((s, i) => {
    const executed = executedActors.has(s.actor);
    return `<label class="suggestion${executed ? ' just-executed' : ''}"><input type="checkbox" data-index="${i}" aria-label="Queue ${s.actor} command" /><span class="selection-mark" aria-hidden="true">✓</span><div class="proposal-top"><span class="actor">${s.actor}</span><span class="queue-state">${executed ? 'EXECUTED' : 'READY'}</span></div><p class="command"><span>COMMAND //</span> ${commandText(s)}</p><p class="reason">${s.reason}</p><p class="impact">${s.impact_summary || ''}</p></label>`;
  }).join('');
  updateSelectionCount();
}
function updateSelectionCount() {
  const selected = [...document.querySelectorAll('#suggestions input:checked')];
  selected.forEach(input => input.closest('.suggestion').classList.add('is-selected'));
  document.querySelectorAll('#suggestions input:not(:checked)').forEach(input => input.closest('.suggestion').classList.remove('is-selected'));
  document.querySelector('#selectedCount').textContent = `${selected.length} queued`;
  document.querySelector('#nextTurnButton').disabled = selected.length === 0;
  document.querySelector('#selectionHelp').hidden = selected.length > 0;
  document.querySelectorAll('.tile.targeted').forEach(tile => tile.classList.remove('targeted'));
  selected.forEach(input => {
    const command = game.suggestions[Number(input.dataset.index)];
    if (command.x != null && command.y != null) document.querySelector(`.tile[data-x="${command.x}"][data-y="${command.y}"]`)?.classList.add('targeted');
  });
}
document.querySelector('#suggestions').addEventListener('change', updateSelectionCount);
document.querySelector('#nextTurnButton').addEventListener('click', async () => {
  const chosen = [...document.querySelectorAll('#suggestions input:checked')].map(input => game.suggestions[Number(input.dataset.index)]);
  if (!chosen.length) return;
  const button = document.querySelector('#nextTurnButton'); button.disabled = true; button.textContent = 'Executing command queue…';
  try {
    const previousGame = game;
    const payload = { commands: chosen, accepted_actions: chosen };
    console.log("Sending next_turn", payload);
    const response = await fetch("http://127.0.0.1:8000/next_turn", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    if (!response.ok) throw new Error(`Request failed: ${response.status}`);
    const nextGame = await response.json();
    console.log("Received next_turn response", nextGame);
    mapFeedback = commandResults(previousGame, nextGame, chosen);
    roverMotion = previousGame.rover.x !== nextGame.rover.x || previousGame.rover.y !== nextGame.rover.y
      ? { from: { x: previousGame.rover.x, y: previousGame.rover.y }, to: { x: nextGame.rover.x, y: nextGame.rover.y } }
      : null;
    executedActors = new Set(chosen.map(command => command.actor));
    game = nextGame; render();
    window.setTimeout(() => {
      mapFeedback.changedTiles = new Set();
      document.querySelectorAll('.tile.newly-discovered').forEach(tile => tile.classList.remove('newly-discovered'));
    }, 1800);
    window.setTimeout(() => {
      roverMotion = null; executedActors = new Set();
      document.querySelectorAll('.tile.rover-departed, .tile.rover-arrived').forEach(tile => tile.classList.remove('rover-departed', 'rover-arrived'));
      document.querySelectorAll('.suggestion.just-executed').forEach(card => {
        card.classList.remove('just-executed');
        card.querySelector('.queue-state').textContent = 'READY';
      });
    }, 650);
  }
  catch (error) {
    console.error("Error during next_turn:", error);
    document.querySelector('#selectionHelp').textContent = 'Command link interrupted. Try the queue again.';
    document.querySelector('#selectionHelp').hidden = false;
  }
  finally { button.textContent = 'Apply commands · Next Sol'; updateSelectionCount(); }
});
document.querySelector('#resetButton').addEventListener('click', async () => { game = await api('/reset', { method: 'POST' }); document.querySelector('#analysisStatus').textContent = ''; document.querySelector('#explanation').innerHTML = '<strong>Deep Space Mission Control:</strong> New rover mission initialized.'; render(); });
document.querySelector('#explainForm').addEventListener('submit', async event => {
  event.preventDefault();
  const question = document.querySelector('#questionInput').value.trim();
  if (!question) return;
  const status = document.querySelector('#analysisStatus'); const answer = document.querySelector('#explanation'); const askButton = document.querySelector('#explainForm button');
  status.textContent = 'Analyzing telemetry…'; answer.hidden = true; askButton.disabled = true;
  try {
    const result = await api('/explain', { method: 'POST', body: JSON.stringify({ question }) });
    answer.innerHTML = `<strong>Deep Space Mission Control:</strong> ${result.explanation}`;
    document.querySelector('#questionInput').value = '';
  } catch (error) {
    answer.innerHTML = '<strong>Deep Space Mission Control:</strong> Mission Control uplink is down; using last known advice.';
  } finally {
    status.textContent = ''; answer.hidden = false; askButton.disabled = false;
    answer.classList.remove('new-answer'); void answer.offsetWidth; answer.classList.add('new-answer');
  }
});
api('/state').then(data => { game = data; render(); }).catch(error => { document.body.innerHTML = `<p style="padding:2rem">Rover console unavailable: ${error.message}</p>`; });
