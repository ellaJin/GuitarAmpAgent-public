import logging
from typing import Any, Dict
from langchain_core.runnables import Runnable

logger = logging.getLogger(__name__)


def logging_middleware(next: Runnable) -> Runnable:
    async def _ainvoke(input: Dict[str, Any], config=None) -> Any:
        logger.info("\n====== [LoggingMW] Input ======")
        logger.info("%s", input)
        result = await next.ainvoke(input, config=config)
        logger.info("====== [LoggingMW] Output ======")
        logger.info("%s", result)
        return result

    class Wrapped(Runnable):
        async def ainvoke(self, i, config=None):
            return await _ainvoke(i, config)

        def invoke(self, i, config=None):
            import asyncio
            return asyncio.run(self.ainvoke(i, config))

    return Wrapped()
