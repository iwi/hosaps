# Backlog

Agreed improvements that aren't scheduled into a phase yet.

## Multiplayer extras

The spec lists these optional mechanics; Phase 5 built steals and sudden death, and these are left:
- **Wager rounds:** before a question, each player stakes some of their points, winning or losing the stake.
- **Rematch:** start a new game in the same room with the same players, instead of opening a new room.
- **Elo-style ratings** for competitive games (spec section 11), planned with Phase 6.

## Question difficulty can be changed

Reported 2026-11-28: some questions are very easy but marked hard or expert. Difficulty is currently set per template (for example, every editor question is "expert" and every runtime question is "hard"), adjusted only by billing order and the player's relationship with the film. It doesn't reflect how famous the film or person actually is.

To do:
- **Manual change.** Let a player rate a question after answering ("too easy" or "too hard"), and let a reviewer set a question's difficulty on the Question bank page. Store the change as an override, so regenerating questions never resets it.
- **Calibration from results.** Once a question (or template) has enough attempts, move its difficulty according to how often players get it right.
- **Better obscurity signals.** Use how well known the film is (store TMDB popularity and vote count when fetching details) and how prominent the person is, instead of the job alone.

## Questions about the film's content (plot, characters)

Done 2026-11-28:
1. **Without AI:** plot summary → film, character → film, which character appears in a film, and plot keywords → film. Adds about 7,000 Story & Characters questions.
2. **AI plot questions:** the pipeline is built (Wikipedia plot → Claude writes → quote check → blind check) but switched off. The API is billed separately from a Claude subscription, and we decided on 2026-11-28 not to pay for it for now. To turn it on later: buy API credit, put `ANTHROPIC_API_KEY` in `.env`, restart the backend, run a 5-film sample from the Questions page and check the cost before running more (a rough estimate is $0.05–0.15 per film). The alternative that costs nothing: Claude Code writes questions in a session and sends them to `POST /api/ai-questions/import`, which applies the same code checks. Done for 5 films on 2026-11-28 (25 questions: Shoplifters, The Triplets of Belleville, A Clockwork Orange, Dr. Strangelove, Fargo).
