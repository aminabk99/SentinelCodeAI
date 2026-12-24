# Which real bugs did the 7B model actually describe?

`real-7b.json` records a comment on a changed line for 31 of 34 bugs, but a comment on the right line can still be about the wrong thing. Claude, an AI model, read each comment next to the original fix and counted it only if it describes the real defect. Vague comments count as misses. By that count the reviewer described **21 of 34**, and it failed the check for 13 of those 21.

| Bug | Described? | Why |
|---|---|---|
| ansible-2 | no | Calls the methods redundant; they call each other forever |
| ansible-3 | yes | Kali is no longer detected from `/etc/os-release` |
| black-1 | yes | `ProcessPoolExecutor` can fail and is no longer handled |
| black-3 | no | Has the meaning of `exists=False` backwards |
| cookiecutter-1 | yes | No explicit encoding when reading the file |
| cookiecutter-2 | no | No findings; only the first matching hook runs |
| fastapi-2 | yes | `dependency_overrides_provider` is not passed on |
| fastapi-3 | no | No findings; models inside lists and dicts are not handled |
| httpie-1 | no | Vague: "may not handle all edge cases" |
| httpie-4 | yes | `Host` is looked up in the wrong headers |
| keras-3 | yes | `compute_mask` is called on layers without mask support |
| keras-4 | no | About something else; an argument is passed in the wrong position |
| luigi-1 | no | About something else; a method is called on the wrong object |
| luigi-2 | yes | The attributes may not exist on the target (misses the lost `return`) |
| matplotlib-2 | yes | `edgecolors` is forced to `face` |
| matplotlib-3 | yes | `_filled` ignores the fill style |
| pandas-1 | yes | Categorical types are no longer excluded |
| pandas-2 | no | Calls a line redundant; tuple keys break |
| PySnooper-2 | no | Notes a removed option, not the encoding problem |
| PySnooper-3 | yes | `output_path` is not defined |
| sanic-1 | yes | Middleware is added in the wrong order |
| sanic-3 | yes | The route's host is no longer extracted |
| scrapy-1 | no | No findings; `None` domains crash the match |
| scrapy-2 | yes | The loop misbehaves when `limit` is not set |
| spacy-1 | no | Vague: "private attributes", not the failing lookup |
| spacy-3 | yes | The pattern needs an attribute that may be absent |
| thefuck-1 | yes | The pattern is too narrow for real command names |
| thefuck-2 | yes | `:` is not the path separator on Windows |
| tornado-1 | yes | Uses `stream`, which may be unset |
| tornado-2 | yes | Chunked responses are handled wrongly |
| tqdm-1 | no | Says `start` is unused; it is passed to the wrong function |
| tqdm-4 | yes | `total` can be missing when it is scaled |
| youtube-dl-1 | yes | Boolean values are no longer treated as booleans |
| youtube-dl-2 | no | Asks for documentation; formats are overwritten |
