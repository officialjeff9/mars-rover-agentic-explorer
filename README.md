# Mars Rover Agentic Explorer 

What this project is

Mars GPT is a small Mars rover mission control sim. You play the role of rover commander: each sol (Martian day), AI subsystems suggest what to do, you choose which commands to trust, and the backend simulates the next day and updates the map with new terrain, rocks, and resources.

How Codex helped build this

Codex in ChatGPT Desktop was my coding partner while building Mars GPT. I used it to scaffold the frontend layout (cockpit panels, rover grid, sidebar), wire up state for the rover and map, and fix TypeScript/JavaScript errors as I iterated. It also helped generate the first version of the “next sol” simulation loop and clean up the command‑handling logic.

How GPT‑5.6 is used in the app

GPT‑5.6 powers the agentic behavior in Mars GPT. For each sol, it runs inside Codex to produce suggestions for Navigation, Geology, Power, and Safety (where to drive, which rocks to scan, how to manage battery, how to avoid hazards). The UI shows these suggestions; the player selects a set of commands, then the backend simulates the outcome and updates the rover’s status and map for the next sol.

How to run it

Clone this repo.

Install dependencies: npm install.

Start the app: npm run dev.

Open http://localhost:3000 in your browser and play through a few sols by queuing AI commands and clicking “Apply Commands · Next Sol.
