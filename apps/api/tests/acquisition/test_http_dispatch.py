import asyncio
from time import monotonic

from acq_support import SEED, A, Site, policy

from civiscope_api.acquisition.fetch import Fetcher
from civiscope_api.contracts import FetchStatus


def test_disconnected_get_has_no_implicit_retry():
    async def disconnect(request):
        request.transport.abort()

    async def scenario():
        site = Site({SEED: disconnect})
        async with site.serve(), Fetcher(site.boundary(), policy()) as fetcher:
            result = await fetcher.get(SEED)
        assert result.status is FetchStatus.NETWORK_ERROR
        assert result.retryable
        assert result.requests_made == len(site.hits) == 1
        assert result.attempts_started == 1

    asyncio.run(scenario())


def test_slow_dns_does_not_count_an_unsent_request():
    async def scenario():
        site = Site()
        async with site.serve():
            boundary = site.boundary()
            resolve = boundary.resolver.resolve

            async def slow_resolve(*args, **kwargs):
                await asyncio.sleep(5)
                return await resolve(*args, **kwargs)

            boundary.resolver.resolve = slow_resolve
            async with Fetcher(boundary, policy()) as fetcher:
                result = await fetcher.get(SEED, deadline=monotonic() + 0.1)
        assert result.status is FetchStatus.TIMEOUT
        assert result.attempts_started == 1
        assert result.requests_made == 0
        assert site.hits == []

    asyncio.run(scenario())


def test_deadline_covers_redirect_policy_wait_and_keeps_first_send():
    async def scenario():
        target = f"{A}/news/final"
        site = Site({SEED: (302, {"Location": target}, "")})

        async def slow_policy(_url):
            await asyncio.sleep(5)
            return True

        async with site.serve(), Fetcher(site.boundary(), policy()) as fetcher:
            started = monotonic()
            result = await fetcher.get(SEED, deadline=started + 0.25, hop_allowed=slow_policy)
            assert monotonic() - started < 1
        assert result.status is FetchStatus.TIMEOUT
        assert result.redirect_chain == (SEED,)
        assert result.requests_made == len(site.hits) == 1
        assert site.hits == [SEED]

    asyncio.run(scenario())
