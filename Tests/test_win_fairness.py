"""Offline checks for the shared turn limit. No adapters, models or wall-clock sleeps."""
import asyncio
from contextlib import AsyncExitStack
import unittest

from fairness import FairSlots


class Fairness(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.slots = FairSlots(3)
        self.started = asyncio.Queue()
        self.jobs = []
        self.active = 0
        self.peak = 0
        self.addAsyncCleanup(self.stop)

    async def stop(self):
        for job in self.jobs:
            job.cancel()
        await asyncio.gather(*self.jobs, return_exceptions=True)

    def queue(self, group, name):
        async def run():
            async with self.slots.group(group):
                self.active += 1
                self.peak = max(self.peak, self.active)
                try:
                    self.started.put_nowait(name)
                    await finish.wait()
                finally:
                    self.active -= 1

        finish = asyncio.Event()
        job = asyncio.create_task(run())
        self.jobs.append(job)
        return job, finish

    async def take(self, count=1):
        async with asyncio.timeout(2):
            return [await self.started.get() for _ in range(count)]

    async def test_two_helpers_per_parent_share_rounds_and_keep_fifo_order(self):
        stops = {}
        for parent in "ABCDEFGH":
            for suffix in "12":
                name = parent + suffix
                stops[name] = self.queue(parent, name)[1]
        first = await self.take(3)
        self.assertEqual(first, ["A1", "B1", "C1"])
        self.assertTrue(self.started.empty())
        for event in stops.values():
            event.set()
        async with asyncio.timeout(2):
            await asyncio.gather(*self.jobs)
        order = first + await self.take(13)
        self.assertEqual(order, [parent + suffix for suffix in "12" for parent in "ABCDEFGH"])
        self.assertEqual((self.active, self.peak), (0, 3))

    async def test_stop_clears_all_queued_and_in_flight_turns_then_capacity_is_reusable(self):
        for index, parent in enumerate("AABBCCDDEE"):
            self.queue(parent, index)
        await self.take(3)
        await self.stop()
        self.assertEqual(self.active, 0)
        self.assertTrue(self.started.empty())
        self.assertFalse(self.slots.locked())
        for parent in "XYZ":
            self.queue(parent, parent)
        self.assertEqual(await self.take(3), ["X", "Y", "Z"])

    async def test_cancel_between_grant_and_resume_returns_the_reserved_slot(self):
        self.slots = FairSlots(1)
        await self.slots.acquire()
        waiting, _ = self.queue("A", "late")
        await asyncio.sleep(0)
        self.slots.release()
        # The dispatch callback runs first. The task is cancelled before its
        # wake-up can enter the body of the async context.
        asyncio.get_running_loop().call_soon(waiting.cancel)
        with self.assertRaises(asyncio.CancelledError):
            await waiting
        self.assertTrue(self.started.empty())
        self.assertFalse(self.slots.locked())

    async def test_exit_stack_legacy_semaphore_and_error_paths_share_one_limit(self):
        with self.assertRaisesRegex(RuntimeError, "abort"):
            async with AsyncExitStack() as stack:
                await stack.enter_async_context(self.slots.group("A"))
                await stack.enter_async_context(self.slots)
                self.assertTrue(await self.slots.acquire())
                stack.callback(self.slots.release)
                self.assertTrue(self.slots.locked())
                raise RuntimeError("abort")
        self.assertFalse(self.slots.locked())
        with self.assertRaises(ValueError):
            self.slots.release()

    async def test_one_parent_can_borrow_all_three_slots_but_a_late_parent_gets_the_next_turn(self):
        jobs = [self.queue("A", f"A{i}") for i in range(6)]
        self.assertEqual(await self.take(3), ["A0", "A1", "A2"])
        self.assertTrue(self.slots.locked())
        self.assertTrue(self.started.empty())
        self.queue("B", "B")
        jobs[0][1].set()
        self.assertEqual(await self.take(), ["B"])
        self.assertEqual(self.peak, 3)

    async def test_cancelling_a_sibling_before_dispatch_keeps_the_remaining_queue_in_order(self):
        async with self.slots.group("A"):
            first, _ = self.queue("A", "A1")
            self.queue("A", "A2")
            self.queue("B", "B1")
            await asyncio.sleep(0)
            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first
            self.assertEqual(await self.take(2), ["B1", "A2"])
            self.assertTrue(self.slots.locked())

    async def test_cancel_only_waiter_in_a_parent_queue_while_all_slots_are_full(self):
        occupied = [self.queue(owner, owner)[1] for owner in "ABC"]
        self.assertEqual(await self.take(3), ["A", "B", "C"])
        self.queue("A", "A2")
        self.queue("B", "B2")
        waiting, _ = self.queue("D", "cancelled")
        self.queue("E", "E1")
        await asyncio.sleep(0)
        waiting.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await waiting
        for event in occupied:
            event.set()
        self.assertEqual(await self.take(3), ["E1", "A2", "B2"])
        self.assertEqual(self.peak, 3)

    async def test_uncontested_first_turns_and_release_do_not_suspend(self):
        marker = asyncio.Event()
        asyncio.get_running_loop().call_soon(marker.set)
        async with AsyncExitStack() as stack:
            for ident in "ABC":
                await stack.enter_async_context(self.slots.group(ident))
            self.assertTrue(self.slots.locked())
        self.assertFalse(self.slots.locked())
        self.assertFalse(marker.is_set())
        await marker.wait()
