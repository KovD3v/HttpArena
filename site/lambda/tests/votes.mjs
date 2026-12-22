// The tier votes, against a local run only - it votes, and leaves votes behind:
// node tests/votes.mjs http://localhost:8080/   (after the data is published to it)

import { randomUUID } from "node:crypto";

const base = new URL(process.argv[2] ?? "http://localhost:8080/");

let failed = 0;

function expect(name, problem) {
    console.log(`${problem ? "FAIL" : "ok  "} ${name}${problem ? `: ${problem}` : ""}`);
    if (problem) failed++;
}

async function vote(voter, framework, tier) {
    const response = await fetch(new URL("api/votes", base), {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ voter, framework, tier })
    });
    return { status: response.status, body: await response.json().catch(() => ({})) };
}

const token = () => randomUUID().replaceAll("-", "");

const frameworks = await fetch(new URL("api/frameworks", base)).then((r) => r.json());
const tiered = Object.keys(frameworks).filter((name) => ["flagship", "emerging", "experimental"].includes(frameworks[name].type ?? "emerging"));
const engine = Object.keys(frameworks).find((name) => frameworks[name].type === "engine");

if (tiered.length < 2) {
    console.log("FAIL nothing published to vote on: publish the data first");
    process.exit(1);
}

const [entry, other] = tiered.slice(-2);
const before = (await fetch(new URL("api/votes", base)).then((r) => r.json()))[entry] ?? { flagship: 0, emerging: 0, experimental: 0 };

const voter = token();

let answer = await vote(voter, entry, "experimental");
expect("a vote counts", answer.status !== 200 ? `answered ${answer.status}` : answer.body.votes.experimental === before.experimental + 1 && answer.body.tier === "experimental" ? null : JSON.stringify(answer.body));

answer = await vote(voter, entry, "flagship");
expect("a second vote replaces the first", answer.status !== 200 ? `answered ${answer.status}` : answer.body.votes.experimental === before.experimental && answer.body.votes.flagship === before.flagship + 1 ? null : JSON.stringify(answer.body));

answer = await vote(voter, entry, null);
expect("tier null takes it back", answer.status !== 200 ? `answered ${answer.status}` : answer.body.votes.flagship === before.flagship && answer.body.tier === undefined ? null : JSON.stringify(answer.body));

const all = await fetch(new URL("api/votes", base)).then((r) => r.json());
expect("api/votes agrees", JSON.stringify(all[entry] ?? before) === JSON.stringify(answer.body.votes) ? null : `${JSON.stringify(all[entry])} against ${JSON.stringify(answer.body.votes)}`);

answer = await vote("short", entry, "emerging");
expect("a short voter token is refused", answer.status === 400 ? null : `answered ${answer.status}`);

answer = await vote(token(), entry, "engine");
expect("a tier other than the three is refused", answer.status === 400 ? null : `answered ${answer.status}`);

answer = await vote(token(), "no such entry", "emerging");
expect("a name that is no entry is 404", answer.status === 404 ? null : `answered ${answer.status}`);

if (engine) {
    answer = await vote(token(), engine, "emerging");
    expect(`an engine (${engine}) is 404`, answer.status === 404 ? null : `answered ${answer.status}`);
}

// 10 votes on one entry from one network in a day; earlier runs may have used some of them
let limited = false;
for (let i = 0; i < 11 && !limited; i++) {
    limited = (await vote(token(), other, "emerging")).status === 429;
}
expect("the 11th vote on one entry from one network in a day is refused", limited ? null : "11 votes went through");

process.exit(failed ? 1 : 0);
