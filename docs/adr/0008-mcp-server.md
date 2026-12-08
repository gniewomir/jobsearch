# ADR 0008: MCP server as a third consumer with curation rights

## Decisions

- an MCP server (stdio transport) exposes stored offers to AI tooling as a third consumer next to the cli pipeline and the tui, reusing the shared persistence layer unchanged and registered with the editor via project-local configuration
- the server is a curating consumer: besides read tools it can change offer status, on par with the tui
- offer listings are served as compact summaries without descriptions; one offer's full record is a separate fetch

## Why

- conversational vetting on live database state inside the editor: the agent can shortlist / reject / mark applied while reviewing, with no scrape run in between
- summaries keep tool responses small — descriptions arrive only on explicit request

## Trade-off accepted

- a second concurrent writer to the database (next to tui and pipeline): serialized by sqlite's WAL journal and busy timeout, but status changes from two sides can interleave
- one more process entry point and a dependency on the MCP SDK in the install
