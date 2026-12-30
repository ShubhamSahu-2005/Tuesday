# Starter rules: a web frontend

Suggestions for setup to offer. A rule counts only once the user takes it; then it gets that decision as its source. How screens look is set in factory/design.md, not here.

## Frontend
- Give every screen that loads data a loading, an empty and an error state. Why: all three happen on the first day.
- Keep server data in the data-fetching library, filters in the address, and the rest in local state. Why: one source for each kind.
- Show the server's error message for a field beside that field. Why: people fix what they can see.
- Keep what the user typed when saving fails. Why: nobody types it twice.
- Hide what the user may not do, and still check it on the server. Why: a hidden button is not a permission.
- Make every action work with the keyboard, with a visible focus. Why: some people have no mouse.
- Turn off a button while its request runs. Why: two fast clicks send two requests.
