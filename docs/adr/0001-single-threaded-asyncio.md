# ADR 0001: Single-threaded concurrency — asyncio + httpx/aiohttp, no multithreading

## Decisions
* one thread using asyncio + httpx/aiohttp (event loop) to parallelize http io
* no multithreading

## Why
* Http calls are orders of magnitude heavier than anything else we do
* Parallelizing http is worth introducing asyncio + httpx/aiohttp event loop
* Parallelizing orders of magnitude cheaper operations is not worth it