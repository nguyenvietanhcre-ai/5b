"""Replace a failed stateless/SQL pool without replaying an uncertain operation."""
import asyncio,concurrent.futures,logging,multiprocessing
from concurrent.futures.process import BrokenProcessPool
from . import platform_api as api

def create(app,attribute):
    if attribute=='bootstrap_workers':
        from .capacity_worker import initialize
        count=app.read_process_count
    elif attribute=='sql_workers':
        from .sql_worker import initialize
        count=1
    else:raise ValueError('Unknown process pool')
    return concurrent.futures.ProcessPoolExecutor(max_workers=count,mp_context=multiprocessing.get_context('spawn'),initializer=initialize,initargs=app.runtime.capacity_worker_args)

async def replace(app,attribute,failed):
    async with app.process_locks[attribute]:
        if app.process_closing or getattr(app,attribute) is not failed:return
        # Wait for the old pool's manager/children to finish before creating
        # replacements. No duplicate owner or temporary extra compute pool.
        await asyncio.to_thread(failed.shutdown,wait=True,cancel_futures=True)
        replacement=create(app,attribute)
        try:
            from .capacity_worker import ready
            count=app.read_process_count if attribute=='bootstrap_workers' else 1
            await asyncio.gather(*(asyncio.get_running_loop().run_in_executor(replacement,ready) for _ in range(count)))
        except BaseException:
            await asyncio.to_thread(replacement.shutdown,wait=True,cancel_futures=True)
            raise
        setattr(app,attribute,replacement)
        app.metrics.append(('worker/recovered-'+attribute,200,0,0))
        logging.warning('Recovered %s; uncertain operations were not replayed',attribute)

async def call(app,attribute,fn,*args):
    pool=getattr(app,attribute)
    try:return await asyncio.get_running_loop().run_in_executor(pool,fn,*args)
    except BrokenProcessPool:
        try:await replace(app,attribute,pool)
        except Exception:logging.exception('Process pool recovery deferred')
        # A write may have committed before its process died. Never retry it
        # internally or acknowledge success; the caller keeps its request key.
        raise api.APIError('Hệ thống đang phục hồi. Em hãy thử lại cùng yêu cầu.',503) from None
