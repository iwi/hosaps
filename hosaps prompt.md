# HOSAPS

## Product & Development Specification

You are an experienced full-stack software engineer, product designer and game developer. Your task is to design and build a browser-based film quiz game currently called **Hosaps**.

You should treat this document as the product specification and source of truth for the project.

Your job is not simply to create a prototype that looks like a quiz. Build a properly structured, extensible application with a reliable data model, a good question-generation system and a foundation for multiplayer gameplay.

When something is not explicitly specified, make sensible engineering and product decisions. Document important decisions and explain any trade-offs.

Do not attempt to build everything at once. Work in clearly defined phases, ensuring that the application remains functional at the end of each phase.




# 1. PRODUCT VISION

Hosaps is a film trivia game built around the films that players have actually watched.

Unlike conventional film trivia games, Hosaps uses players' Letterboxd viewing histories to create personalised quizzes.

The central idea is:

**How well do you really know the films you've watched?**

Players import their Letterboxd history, select question categories and play quizzes based on their viewing history.

The game should support:

- Single-player games.
- Competitive multiplayer.
- Cooperative multiplayer.
- Personal statistics and progression.
- A growing database of films, questions and answers.

The experience should be entertaining, intelligent, occasionally surprising and rewarding for serious film enthusiasts.

It should feel like a combination of Letterboxd, a well-designed pub quiz and a film enthusiast's encyclopaedia.

The application should initially be designed for personal use but architected so it can eventually support multiple users and hosted multiplayer games.




# 2. PLATFORM AND TECHNOLOGY

The application must run in a web browser.

Choose a modern, maintainable technology stack.

Suggested architecture:

- Frontend: React with TypeScript.
- Styling: Tailwind CSS or an equivalent modern styling solution.
- Backend: Python with FastAPI, or another appropriate backend framework.
- Database: DuckDB.
- Real-time multiplayer: WebSockets.
- Deployment: Docker-compatible architecture.

These are suggestions, not absolute requirements. You may recommend alternatives if there are compelling technical reasons.

Important architectural requirements:

1. The browser must not access DuckDB directly in a multi-user deployment.
2. Database access should be handled by the backend.
3. The architecture must support multiple concurrent players.
4. Multiplayer game state should be managed centrally.
5. Question generation should be separate from the frontend and game presentation.
6. External metadata providers should be accessed through modular integrations.
7. The application should be easy to run locally.

DuckDB is the required persistent database.

Design the database so that it can support analytical queries across players, games, films, questions and answers.

Do not introduce unnecessary infrastructure or services.




# 3. LETTERBOXD INTEGRATION

Letterboxd is the primary source of information about which films players have watched.

The application should support importing Letterboxd data.

Investigate the available Letterboxd integration options before implementing this functionality.

Do not assume unrestricted API access.

Preferred import methods:

1. Official Letterboxd API, if access is available and permitted.
2. Official Letterboxd CSV export.
3. Other permitted import methods if appropriate.

Do not build an integration that violates Letterboxd's terms of service.

The application should support importing:

- Watched films.
- Watch dates.
- Film ratings.
- Reviews, if available and permitted.
- Film identifiers.
- Other useful viewing-history information.

Each player should have a personal film collection.

The application must distinguish between:

- Films the player has watched.
- Films the player has rated.
- Films the player has reviewed.
- Films shared with other players.
- Films for which sufficient information exists to generate questions.

Support re-importing and updating viewing histories without creating duplicate records.

Provide a manual CSV import option even if an API integration is eventually implemented.

The import process should:

- Validate the imported data.
- Identify duplicate films.
- Match films to canonical film records.
- Report unmatched films.
- Allow users to inspect import results.
- Preserve existing data when updating an import.




# 4. FILM METADATA

Letterboxd should determine which films belong to a player's collection, but it should not be the only source of film information.

Create a modular metadata system.

Investigate and potentially integrate:

- TMDB: film metadata, posters, images, cast and crew.
- Wikidata: structured information and relationships.
- MusicBrainz: music-related information.
- Other reputable sources where appropriate.

Respect API terms, licensing restrictions and attribution requirements.

For each film, store as much useful information as is reliably available:

- Title.
- Original title.
- Release year.
- Director.
- Cast.
- Crew.
- Screenwriter.
- Cinematographer.
- Composer.
- Editor.
- Production companies.
- Countries of production.
- Languages.
- Runtime.
- Genres.
- Plot summary.
- Poster.
- Stills.
- Aspect ratio.
- Colour or black-and-white status.
- Film format, where known.
- Awards and nominations.
- Soundtrack information.
- Production anecdotes.
- Interesting trivia.

Not every film will have all this information.

Missing information should never be invented.

Store metadata provenance: where each piece of information came from, when it was retrieved and how reliable it is.




# 5. QUESTION CATEGORIES

Players should be able to select which categories they want to play.

Implement the following categories:

### Cast & Crew

- Directors.
- Actors and actresses.
- Character names.
- Screenwriters.
- Cinematographers.
- Editors.
- Composers.
- Producers.

### Story

- Plot events.
- Character relationships.
- Important scenes.
- Locations within the story.
- Beginning and ending.
- Specific events and sequences.

### Music & Sound

- Original soundtrack.
- Composers.
- Songs appearing in the film.
- Music associated with particular scenes.
- Sound design.

### Production

- Production year.
- Filming locations.
- Production companies.
- Budget, where reliable.
- Casting decisions.
- Production anecdotes.
- Interesting behind-the-scenes facts.

### Technical

- Colour or black and white.
- Aspect ratio.
- Runtime.
- Film format.
- Camera technology.
- Special effects.
- Editing techniques.
- Cinematographic characteristics.

### Cinematography

- Director of photography.
- Visual style.
- Camera movements.
- Lighting.
- Shot composition.
- Notable visual sequences.

### Awards & Reception

- Awards.
- Nominations.
- Festival appearances.
- Critical reception.
- Box office performance.

### Quotes

- Famous dialogue.
- Identify who said a quote.
- Complete a quote.
- Identify the film from a quote.

### Connections

- Shared actors.
- Shared directors.
- Shared cinematographers.
- Films connected by production personnel.
- Films sharing unusual characteristics.
- Connections between different films in a player's collection.

### Posters & Images

- Identify films from posters.
- Identify films from stills.
- Identify actors from production images.
- Recognise visual elements.

### Behind the Scenes

- Production anecdotes.
- Casting stories.
- Accidents.
- Controversies.
- Interesting historical details.

### Firsts & Lasts

- Directorial debuts.
- Actors' first or final appearances in a particular role or franchise.
- Career milestones.
- Other interesting chronological facts.

Categories should be modular so additional categories can be added later.




# 6. QUESTION TYPES

Do not restrict the game to multiple-choice questions.

Support different question formats:

1. Multiple choice.
2. True or false.
3. Free-text answers.
4. Image identification.
5. Audio identification.
6. Ordering questions.
7. Matching questions.
8. Closest-wins numerical questions.
9. Odd-one-out questions.
10. Film connection questions.

Examples:

Multiple choice:
Who directed this film?

True or false:
This film was shot entirely in black and white.

Free text:
Name the actor who plays the detective.

Ordering:
Put these four films in chronological order.

Closest wins:
How many minutes long is this film?

Odd one out:
Which of these films was not directed by Stanley Kubrick?

Connections:
Which actor appears in all three films?

For free-text questions, implement sensible answer matching, including spelling variations, alternative names and character names where appropriate.

Do not require exact string matches when an answer is substantively correct.




# 7. QUESTION GENERATION ENGINE

This is one of the most important components of Hosaps.

Create a dedicated question-generation engine.

Use a hybrid approach:

### Deterministic questions

Generate questions directly from structured, verified metadata.

Examples:

- Who directed the film?
- In which year was it released?
- Who played a particular character?
- What was the runtime?
- Who composed the soundtrack?

### AI-generated questions

Use an LLM for questions requiring more contextual understanding.

Examples:

- Questions about plot details.
- Production anecdotes.
- Interesting connections.
- Questions involving particular scenes.
- More creative trivia.

AI-generated questions must be checked before entering the playable question bank.

Never allow an LLM to invent facts or answers.

### Question verification

Every question should have:

- A question ID.
- A film ID, or relevant film IDs.
- Category.
- Difficulty.
- Question type.
- Question text.
- Correct answer.
- Alternative acceptable answers.
- Incorrect answers, where applicable.
- Explanation.
- Source references.
- Verification status.
- Creation date.
- Last verification date.

Questions should have a confidence or reliability rating.

Questions without sufficient evidence should not be included in normal gameplay.

### Question reuse

Store generated questions in the database.

Avoid repeatedly generating the same questions.

Track how often each question has been used and how players perform on it.

Support flagging questions as incorrect or ambiguous.

There should eventually be a way to review and approve questions manually.




# 8. DIFFICULTY AND PERSONALISATION

Support at least four difficulty levels:

- Easy.
- Medium.
- Hard.
- Expert.

Difficulty should be determined by both the obscurity of the information and the player's relationship with the film.

Consider personalisation based on:

- How long ago the player watched the film.
- Their rating of the film.
- Whether they reviewed it.
- Whether they have watched it multiple times.
- Previous performance on related questions.

For example:

Easy:
Who directed a film the player rated five stars?

Medium:
Which actor played a secondary character?

Hard:
Who was the cinematographer?

Expert:
Which song plays during a particular scene?

Allow players to configure difficulty globally or individually by category.

Include a progressive hint system.

Players can request hints, but hints should reduce the points available.




# 9. GAME MODES

Implement the following game modes.

## Solo Mode

Players compete against their own previous performances.

Configuration options:

- Number of questions: 10, 20, 30 or custom.
- Categories.
- Difficulty.
- Random or selected films.
- Film release period.
- Genre.
- Rating range.
- Questions about all watched films or a selected subset.

Show a results screen at the end.

## Competitive Multiplayer

Players join a game room using a unique room code.

The system should:

1. Allow players to join a room.
2. Collect their Letterboxd viewing histories.
3. Calculate the intersection of films watched by all players.
4. Show the number of shared films.
5. Generate a quiz based only on films everyone has watched.
6. Allow the host to configure categories, difficulty and game length.
7. Start the game when everyone is ready.

All players should receive the same questions.

Scoring should consider:

- Correct answers.
- Response time.
- Difficulty.
- Hints used.

Implement optional mechanics:

- Speed bonuses.
- Stealing points after incorrect answers.
- Wager rounds.
- Sudden death.

The game should support at least 2 players and be architected to support larger groups.

Handle player disconnections gracefully.

The game should not become stuck if a player disconnects or fails to answer.

## Cooperative Multiplayer

Players work together towards a shared score.

Implement:

- Shared points.
- Limited lives or mistakes.
- Team progression.
- A final team score.

## Head-to-Head

Two players compete directly.

Both receive the same questions, with a limited time to answer.

The first correct answer receives the points.




# 10. MULTIPLAYER SHARED FILM UNIVERSE

Before multiplayer games, show a shared-film overview.

Include:

- Number of films watched by everyone.
- Number of films available for quiz questions.
- Most common directors.
- Most common actors.
- Most common decades.
- Common genres.
- Highest-rated shared films.
- Interesting connections between players' viewing histories.

This should be an entertaining pre-game experience.

The game must never ask a question about a film that one of the players has not watched.

If there are insufficient shared films, explain this and allow players to adjust the game settings.




# 11. SCORING

Create a transparent scoring system.

Suggested starting point:

- Easy: 100 points.
- Medium: 200 points.
- Hard: 300 points.
- Expert: 500 points.

Add optional bonuses for:

- Fast answers.
- Consecutive correct answers.
- Correct answers without hints.

Penalise hints appropriately.

Make scoring configurable so it can be balanced through testing.

For competitive multiplayer, consider an Elo-like player rating system that adjusts according to the strength of opponents and game results.

Store all scoring events in the database.




# 12. PROGRESSION AND ACHIEVEMENTS

Create a progression system.

Track:

- Total games played.
- Total questions answered.
- Overall accuracy.
- Accuracy by category.
- Average response time.
- Best category.
- Weakest category.
- Favourite directors.
- Most recognised actors.
- Films with the most incorrect answers.

Implement achievements.

Examples:

- Cinephile: Answer 100 questions correctly.
- Kubrickian: Answer 10 Kubrick questions correctly.
- Completionist: Answer questions about 100 different films.
- Musical Ear: Answer 10 music questions correctly.
- Encyclopaedia: Complete a game without hints.
- Film Buff: Play 50 games.
- Obscure Knowledge: Correctly answer questions about particularly obscure films.

Achievements should be extensible.




# 13. THE HOSAPS FILM BRAIN

Develop a player knowledge profile that evolves over time.

The system should learn from:

- Films watched.
- Films rated.
- Questions answered correctly.
- Questions answered incorrectly.
- Response times.
- Categories played.
- Hints requested.

Use this information to create a profile of each player's film knowledge.

For example:

"You know your directors, but your knowledge of cinematography needs work."

"You have watched 17 David Lynch films but struggle with questions about their soundtracks."

"You are particularly good at recognising actors from the 1970s."

The system should use this profile to recommend future quizzes and adjust question difficulty.

This feature should be developed progressively rather than becoming a dependency for the initial MVP.




# 14. DAILY CHALLENGE

Implement a daily challenge mode.

All players should receive the same questions on a given day.

Players can:

- Complete the challenge once.
- Compare scores with friends.
- View daily rankings.
- See historical performance.

Questions should be selected independently of individual viewing histories if a global daily leaderboard is used.

Alternatively, support friend-group daily challenges using shared film collections.




# 15. STATISTICS AND ANALYTICS

Store sufficient information to support detailed analysis.

Examples:

- Which questions are most frequently answered incorrectly?
- Which categories are easiest?
- Which films generate the most questions?
- Which actors are most commonly recognised?
- Which players know cinematography best?
- Which decades generate the highest scores?
- Which questions take the longest to answer?
- How does performance change over time?

Create a statistics dashboard.

Make use of DuckDB's analytical capabilities.

The database should retain individual answers and game events, not just aggregated scores.




# 16. QUESTION SOURCES AND LEARNING

Every question should have an explanation and source references.

After answering, players should be able to see:

- The correct answer.
- A short explanation.
- Interesting additional information.
- Sources supporting the answer.

Where possible, provide links to authoritative sources.

This should make the game educational as well as competitive.

Players should also be able to flag incorrect or ambiguous questions.




# 17. INTERFACE AND DESIGN

The visual identity should be dark, cinematic and sophisticated.

Take inspiration from:

- Letterboxd.
- Film festival websites.
- Cinema ticketing interfaces.
- Well-designed pub quiz applications.

Avoid generic mobile-game aesthetics.

Suggested visual direction:

- Dark background.
- Strong typography.
- Restrained use of colour.
- Film posters and stills as visual elements.
- Subtle animations.
- Clear, readable question layouts.
- Excellent desktop and mobile browser support.

The interface should feel like something designed for people who genuinely love cinema.

Important screens:

1. Home/dashboard.
2. Player profile.
3. Letterboxd import.
4. Film collection.
5. Game configuration.
6. Multiplayer lobby.
7. Shared film universe.
8. Quiz screen.
9. Answer reveal.
10. Game results.
11. Statistics dashboard.
12. Achievements.
13. Question review.

Do not sacrifice usability for visual effects.




# 18. DUCKDB DATABASE

DuckDB must be the persistent database.

Design a proper relational schema.

At minimum, consider these entities:

- users
- letterboxd\_accounts
- films
- film\_external\_ids
- watched\_films
- film\_ratings
- film\_reviews
- people
- film\_credits
- film\_metadata
- metadata\_sources
- questions
- question\_answers
- question\_sources
- games
- game\_players
- game\_questions
- player\_answers
- game\_events
- player\_statistics
- achievements
- player\_achievements
- multiplayer\_rooms

Use appropriate primary keys, foreign keys, indexes and constraints where supported.

Avoid storing duplicated film metadata for every player.

A film should have one canonical record, with separate relationships connecting it to individual players.

Store timestamps for important events.

Support database migrations and backups.

Document the schema.




# 19. SECURITY AND RELIABILITY

Implement sensible security practices.

- Never expose API keys in the browser.
- Validate imported files.
- Sanitize user-generated content.
- Protect multiplayer rooms from unauthorized access.
- Validate all answers server-side.
- Do not trust client-side scores.
- Handle failed external API requests.
- Handle incomplete metadata.
- Handle database errors gracefully.
- Avoid losing game progress when a browser refreshes.
- Provide sensible error messages.

Respect external services' rate limits and terms of use.




# 20. DEVELOPMENT ROADMAP

Build the application in phases.

Do not attempt to implement the entire specification in one pass.

## Phase 1: Foundation

- Set up the project.
- Establish frontend and backend architecture.
- Set up DuckDB.
- Implement database migrations.
- Create the basic interface.
- Implement player profiles.
- Implement Letterboxd CSV import.
- Match imported films to canonical film records.
- Display the player's film collection.

At the end of this phase, I should be able to run the application locally, import my Letterboxd history and browse my films.

## Phase 2: Metadata

- Integrate film metadata providers.
- Retrieve cast and crew information.
- Retrieve technical information.
- Retrieve posters and images.
- Store source references.
- Handle incomplete metadata.

At the end of this phase, the application should have a useful film database.

## Phase 3: Question Engine

- Implement deterministic question generation.
- Implement multiple question categories.
- Implement multiple question types.
- Implement question verification.
- Implement question storage.
- Implement difficulty levels.
- Implement hints.

At the end of this phase, it should be possible to generate and play a complete quiz.

## Phase 4: Solo Mode

- Game configuration.
- Quiz interface.
- Scoring.
- Answer reveals.
- Results screen.
- Personal statistics.
- Question history.

At the end of this phase, the solo experience should be complete and enjoyable.

## Phase 5: Multiplayer

- Room creation.
- Room codes.
- Player joining.
- Shared film intersections.
- Multiplayer lobby.
- WebSocket communication.
- Competitive scoring.
- Cooperative mode.
- Head-to-head mode.
- Disconnection handling.

At the end of this phase, multiple players should be able to play together in real time.

## Phase 6: Advanced Features

- AI-generated questions.
- Images and audio questions.
- Film Brain.
- Achievements.
- Daily challenges.
- Elo ratings.
- Advanced statistics.
- Question reporting and moderation.




# 21. DEVELOPMENT PRINCIPLES

Follow these principles throughout development.

1. Prioritise functionality and correctness over feature quantity.
2. Keep the application runnable at every development stage.
3. Write clean, modular and documented code.
4. Avoid unnecessary complexity.
5. Separate frontend, backend, database and question-generation responsibilities.
6. Make external integrations replaceable.
7. Do not hardcode API credentials.
8. Do not invent film facts or quiz answers.
9. Store question provenance.
10. Make the game extensible.

Write automated tests for important functionality.

In particular, test:

- Letterboxd imports.
- Film matching.
- Database relationships.
- Question generation.
- Answer validation.
- Scoring.
- Shared film intersections.
- Multiplayer state management.

Provide:

- A README.
- Installation instructions.
- Local development instructions.
- Environment variable documentation.
- Database documentation.
- API documentation.
- A clear explanation of the architecture.




# 22. HOW TO START

Before writing substantial amounts of code:

1. Inspect the available development environment.
2. Review this specification.
3. Propose the architecture and technology stack.
4. Identify potential technical limitations, especially around Letterboxd integration and external metadata.
5. Propose the initial database schema.
6. Identify the main risks and dependencies.
7. Present a phased implementation plan.

Do not spend excessive time planning or create an unnecessarily elaborate architecture.

Once the plan is agreed, start implementing Phase 1.

Make reasonable decisions autonomously rather than asking for approval for every small detail.

If you encounter a significant architectural decision that could affect future development, explain the options and recommend one.

At the end of each phase:

- Summarise what has been implemented.
- Explain how to run it.
- List outstanding issues.
- Run relevant tests.
- Identify the next steps.

The ultimate goal is to create a genuinely enjoyable film quiz game, not merely a technical demonstration.

**Remember the central philosophy of Hosaps:**

A game about the films you've seen, the things you've noticed, the things you've forgotten, and how well you really know cinema.