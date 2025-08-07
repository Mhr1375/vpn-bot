"""Health check API for the VPN bot."""

import asyncio
import logging
from typing import Dict, Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
import uvicorn

from .config import config
from .scheduler import get_scheduler

logger = logging.getLogger(__name__)

app = FastAPI(title="VPN Bot Health Check", version="1.0.0")


@app.get("/health")
async def health_check() -> Dict[str, Any]:
    """Health check endpoint."""
    try:
        # Check scheduler status
        scheduler_status = "unknown"
        try:
            scheduler = get_scheduler()
            scheduler_status = "running" if scheduler.scheduler.running else "stopped"
        except RuntimeError:
            scheduler_status = "not_initialized"
        
        # Get basic statistics
        try:
            scheduler = get_scheduler()
            stats = await scheduler.get_statistics()
        except Exception as e:
            logger.warning(f"Could not get statistics: {e}")
            stats = {"error": str(e)}
        
        return {
            "status": "healthy",
            "scheduler": scheduler_status,
            "statistics": stats
        }
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        raise HTTPException(status_code=500, detail=f"Health check failed: {e}")


@app.get("/")
async def root() -> Dict[str, str]:
    """Root endpoint."""
    return {"message": "VPN Bot Health Check API", "status": "online"}


def start_health_server() -> None:
    """Start the health check server."""
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=config.HEALTH_CHECK_PORT,
        log_level="warning"  # Reduce logging noise
    )


async def start_health_server_async() -> None:
    """Start the health check server asynchronously."""
    config_uvicorn = uvicorn.Config(
        app,
        host="0.0.0.0",
        port=config.HEALTH_CHECK_PORT,
        log_level="warning"
    )
    server = uvicorn.Server(config_uvicorn)
    await server.serve()


if __name__ == "__main__":
    start_health_server() 