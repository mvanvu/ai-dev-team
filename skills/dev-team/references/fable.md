# Fable policy

Fable costs about twice Opus and its turns are slower, so the leader never chooses it on its own: only the run's Fable policy, set by the user, allows it.

## Cases where Fable fits
1. A task still fails after 2 fix rounds (escalation, dev-team Phase 4 step 3).
2. A bug that is hard to reproduce: intermittent, a race, or only on a real environment.
3. A task that is high-risk **and** complex: spans several modules, involves concurrency or money, or migrates a lot of data.
4. A full security audit; a threat model of a spec that handles money, auth across several parties or personal data.
5. A design the user rejected twice (UI design mode, `ai-dev-team:ui-ux-design` → `references/design-gate.md` §4): the next revision runs on Fable.
6. A plan review that still fails after two rounds (the round-3 qc and the reviewer adjudicator, `ai-dev-team:qa-verification` → `references/e2e-quality.md` §2).
7. The synthesis agent (opus by default) of a greenfield product's request research (`references/request-research.md`).

## Setting the policy
AskUserQuestion blocks the session until the user answers, so the leader never waits on a Fable question mid-build. It asks for a policy once per run, while the user is present, in the first AskUserQuestion it makes anyway (Phase 2 questions or the plan gate), header `Model`, listing the tasks that already meet case 3 or 4 and the cost:
- `Use Fable automatically, report it` (`auto`) — every case above runs on Fable without asking; each use is reported.
- `Ask each time` (`ask`) — the leader asks when a case arises; that task waits for the answer (a user away from the machine holds it up). The options per case are `Use Fable` and `Keep <proposed model>`.
- `Never use Fable` (`never`) — the proposed model runs in every case.

When the question is asked for hang-up mode (the `/hangs-up` collection, or any time the user will be away), `auto` is the first option, labelled `Use Fable automatically, report it (Recommended)`: with `ask`, every case that comes up while the user is away holds its task until they return.

The answer goes in the board notes as `fable-policy: auto | ask | never (user, <time>)`; a resume keeps it, and it lasts until this run's workspace is archived. Routes that ask the user nothing (light tier) use `ask`. The policy covers only the cases above — every other spawn keeps its model from the Model per role table. The user can change it at any time ("stop using Fable", "use Fable from now on"): update the note, applied from the next spawn; agents already running finish on their model. The Phase 6 report lists every agent that ran on Fable: task, role, case and why.
