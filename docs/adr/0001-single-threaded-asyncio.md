# ADR 0001: Single-threaded concurrency — asyncio + httpx/aiohttp, no multithreading

## Decisions
* one thread using asyncio + httpx/aiohttp to parallelize http io
* no multithreading

## Why
* Http calls are orders of magnitude heavier than anything else we do
* Parallelizing http is worth introducing asyncio + httpx/aiohttp event loop
* Parallelizing blocking operations that are orders of magnitude cheaper than http io is not worth complexity of keeping project entirely thread safe
* SQLite writes are always serial