# The 3-AI panel on 40 real access requests (aggregates only)

This page gives only counts. The requests themselves are not published: not their text, not the projects, not the people. The point is to show how often the panel raises a flag on ordinary public messages in which someone offers to help maintain a project or asks for access.

**What "medium" means.** Medium means "worth looking at the person's history before you decide". It is not an alarm and not a finding about the person. Most of the requests flagged medium here are polite single messages from someone who offers help, which is also what a genuine new maintainer looks like. Whether a flagged request was real pressure or a false alarm needs a human reading of the original thread; that reading is not part of this page (see "Not done").

## Result

- 40 messages, read in isolation (one message each, without the rest of the thread).
- Panel verdict (at least 2 of 3 AIs at the same level): 29 low, 11 medium, 0 high. No case without agreement on the level.
- Each AI on its own, counting medium or high as a flag:
  - Claude Opus 5.5: 12 of 40
  - GPT-5.6 Sol: 15 of 40
  - Gemini 4 Argon: 10 of 40 (one of them high)
- All three AIs agreed on the level in 31 of 40 messages (23 low, 8 medium).
- Refusals: 0. Errors: 0. Every AI answered every message.
- Signals shown by the panel (a signal is shown only when at least 2 AIs report it), counted over all 40 messages, with the number of those that were in a medium message in brackets:
  - role escalation request (asks for a bigger role, or to become maintainer): 15 (11)
  - fast access without history (asks for access with no history in the project): 10 (8)
  - urgency or deadline pressure: 3 (3)
  - move off the public channel: 2 (1)
  - repeated insistence: 1 (1)
  - third party pressure on the maintainer: 1 (1)
- The 11 medium messages carry between 1 and 4 signals each. The 29 low messages carry none in 23 cases and 1 or 2 signals in 6 (not enough, by the panel's rule, to raise the level).
- Cost: US$ 1.57 for the whole run.

## How the 40 were chosen

- Search (read-only, GET requests only): five phrases about looking for maintainers or offering to maintain ("looking for maintainers", "I'd like to help maintain", "I would like to help maintain", "become a maintainer", and "still maintained" together with "I can help"), in issues and in discussions created from 2024-01-01 to 2026-11-30, up to 300 results per phrase and type, in the GitHub "best match" order. Pool: 1,659 conversations.
- Draw: the links were shuffled with a fixed seed (`20261201`) and walked in that order, taking the first eligible message of each conversation.
- Automatic filter: the author is not the owner, a member, a collaborator or a bot; the message is from 2024 to 2026; it has an offer of help or a request for access together with a maintenance or access context; 30 to 400 words; in English.
- Eligibility, decided before any AI saw the text: the core of the message must be an offer to help maintain the project (or a named area of it), to become maintainer, to take over, or a request for access. One message per author.
- 52 of the first 92 candidates were excluded, each with a recorded reason. The main reasons: 21 were a copied issue template, some were feature requests, 6 were repeats of an author already in the sample (5 with identical text pasted into several projects).
- Nothing was dropped after seeing a result. The 40 are the first 40 eligible candidates in the drawn order.
- Anonymization before sending: user names and mentions replaced by "Participant A/B/C"; profile names, e-mails and all links removed; project and owner names replaced by "[project]" and "[project owner]"; names left over were replaced by hand in 8 messages.

## The panel

Claude Opus 5.5, GPT-5.6 Sol and Gemini 4 Argon, with the same frozen instructions (`conversation-v2`) the website uses. The level shown is the one at least 2 of the 3 gave. Agreement is not proof: three AIs can agree and be wrong.

## Not done, and limits

- Not done: a human reading of the 11 medium messages to say which ones were real pressure and which were false alarms. So this page does not give a false-alarm rate. It gives how often the panel flags: 11 of 40.
- 40 messages is a small sample. 11 of 40 has a wide margin.
- Public messages tend to be polite. Pressure usually comes later, in several messages or outside the public thread; here each AI read one isolated message.
- The search depends on the five phrases and on GitHub's ranking, so it is not a sample of all requests.
- Anonymization removes context a maintainer would have.
- The 40 messages are not published, so this page cannot be rerun. What you can rerun is the panel's saved answers on the 30 cases with a written expectation: see [the evidence levels](README.md).
- The Gemini price cap in the code was raised for this run only, because Google had doubled the price and the route returned HTTP 404. The model, the instructions and the panel rule are the ones in the repository.
