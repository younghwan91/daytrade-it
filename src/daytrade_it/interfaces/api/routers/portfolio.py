"""Portfolio API router."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, ValidationError

from daytrade_it.domain.value_objects.ticker import Ticker
from daytrade_it.interfaces.api.dependencies import (
    CorrelationIdDep,
    CurrentUserDep,
    DbSessionDep,
)
from daytrade_it.interfaces.api.schemas import PaginatedResponse

router = APIRouter()


# ============================================================================
# Request/Response Schemas
# ============================================================================


class PositionResponse(BaseModel):
    """Position response schema."""

    id: UUID
    ticker: str
    quantity: Decimal
    average_price: Decimal
    current_price: Decimal | None = None
    market_value: Decimal | None = None
    cost_basis: Decimal
    unrealized_pnl: Decimal | None = None
    return_pct: Decimal | None = None
    is_long: bool
    opened_at: datetime
    created_at: datetime
    updated_at: datetime

    class Config:
        """Pydantic config: allow construction from ORM/entity attributes."""

        from_attributes = True


class PortfolioOverview(BaseModel):
    """Portfolio overview response schema."""

    total_value: Decimal = Field(description="Total portfolio value")
    cash_balance: Decimal = Field(description="Available cash balance")
    positions_value: Decimal = Field(description="Total value of open positions")
    total_unrealized_pnl: Decimal = Field(description="Total unrealized P&L")
    total_realized_pnl: Decimal = Field(description="Total realized P&L")
    position_count: int = Field(description="Number of open positions")
    long_positions: int = Field(description="Number of long positions")
    short_positions: int = Field(description="Number of short positions")
    buying_power: Decimal = Field(description="Available buying power")
    margin_used: Decimal = Field(description="Margin currently in use")
    day_pnl: Decimal = Field(description="Today's P&L")
    day_pnl_pct: float = Field(description="Today's P&L percentage")
    updated_at: datetime


class PerformanceMetrics(BaseModel):
    """Portfolio performance metrics response schema."""

    total_return: Decimal = Field(description="Total return amount")
    total_return_pct: float = Field(description="Total return percentage")
    daily_return_pct: float | None = Field(
        default=None,
        description="Average daily return",
    )
    weekly_return_pct: float | None = Field(
        default=None,
        description="Weekly return",
    )
    monthly_return_pct: float | None = Field(
        default=None,
        description="Monthly return",
    )
    ytd_return_pct: float | None = Field(
        default=None,
        description="Year-to-date return",
    )
    sharpe_ratio: float | None = Field(
        default=None,
        description="Sharpe ratio",
    )
    sortino_ratio: float | None = Field(
        default=None,
        description="Sortino ratio",
    )
    max_drawdown: float | None = Field(
        default=None,
        description="Maximum drawdown percentage",
    )
    max_drawdown_duration: int | None = Field(
        default=None,
        description="Max drawdown duration in days",
    )
    volatility: float | None = Field(
        default=None,
        description="Portfolio volatility",
    )
    beta: float | None = Field(
        default=None,
        description="Portfolio beta vs benchmark",
    )
    alpha: float | None = Field(
        default=None,
        description="Portfolio alpha vs benchmark",
    )
    win_rate: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Win rate",
    )
    profit_factor: Decimal | None = Field(
        default=None,
        description="Profit factor",
    )
    calmar_ratio: float | None = Field(
        default=None,
        description="Calmar ratio",
    )
    period_start: datetime | None = None
    period_end: datetime | None = None


class ClosePositionRequest(BaseModel):
    """Request to close a position."""

    quantity: Decimal | None = Field(
        default=None,
        gt=0,
        description="Quantity to close (None = close all)",
    )
    limit_price: Decimal | None = Field(
        default=None,
        gt=0,
        description="Limit price (optional, market order if not specified)",
    )


class ClosePositionResponse(BaseModel):
    """Response after closing a position."""

    ticker: str
    quantity_closed: Decimal
    exit_price: Decimal | None = None
    realized_pnl: Decimal | None = None
    remaining_quantity: Decimal
    status: str
    message: str


# ============================================================================
# Endpoints
# ============================================================================


@router.get(
    "",
    response_model=PortfolioOverview,
    summary="Get portfolio overview",
    description="Get a comprehensive overview of the portfolio including value, P&L, and positions summary.",
)
async def get_portfolio_overview(
    db: DbSessionDep,
    current_user: CurrentUserDep,
) -> PortfolioOverview:
    """Get portfolio overview.

    Placeholder: no calculation is implemented; every amount is 0 and ``updated_at`` is now (UTC).

    Args:
        db: Async DB session, or None when the database is not configured (unused).
        current_user: Authenticated user (mock placeholder; unused).

    Returns:
    - Total portfolio value and cash balance
    - Positions value and counts
    - Unrealized and realized P&L
    - Buying power and margin info
    - Daily P&L
    """
    from datetime import UTC

    # TODO: Implement actual portfolio calculation
    return PortfolioOverview(
        total_value=Decimal("0"),
        cash_balance=Decimal("0"),
        positions_value=Decimal("0"),
        total_unrealized_pnl=Decimal("0"),
        total_realized_pnl=Decimal("0"),
        position_count=0,
        long_positions=0,
        short_positions=0,
        buying_power=Decimal("0"),
        margin_used=Decimal("0"),
        day_pnl=Decimal("0"),
        day_pnl_pct=0.0,
        updated_at=datetime.now(UTC),
    )


@router.get(
    "/positions",
    response_model=PaginatedResponse[PositionResponse],
    summary="Get open positions",
    description="Retrieve a paginated list of open positions.",
)
async def list_positions(
    db: DbSessionDep,
    current_user: CurrentUserDep,
    ticker: str | None = Query(
        default=None,
        description="Filter by stock ticker (KRX 6-digit code, e.g. '005930')",
        min_length=6,
        max_length=6,
    ),
    side: str | None = Query(
        default=None,
        description="Filter by side (long/short)",
        pattern="^(long|short)$",
    ),
    page: int = Query(default=1, ge=1, description="Page number"),
    page_size: int = Query(default=20, ge=1, le=100, description="Items per page"),
) -> PaginatedResponse[PositionResponse]:
    """List open positions with optional filtering.

    Filters:
    - ticker: Filter by stock ticker symbol
    - side: Filter by position side (long/short)

    Placeholder: no query is run yet; always returns an empty page.

    Args:
        db: Async DB session, or None when the database is not configured (unused).
        current_user: Authenticated user (mock placeholder; unused).
        ticker: Six-digit KRX code filter (unused).
        side: ``long`` or ``short`` filter (unused).
        page: Page number (1-indexed).
        page_size: Items per page (1-100).

    Returns:
        An empty paginated response for the requested page.
    """
    # TODO: Implement actual database query
    return PaginatedResponse.create(
        items=[],
        total=0,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/performance",
    response_model=PerformanceMetrics,
    summary="Get performance metrics",
    description="Get detailed portfolio performance metrics and risk statistics.",
)
async def get_performance_metrics(
    db: DbSessionDep,
    current_user: CurrentUserDep,
    date_from: datetime | None = Query(
        default=None,
        description="Performance period start date",
    ),
    date_to: datetime | None = Query(
        default=None,
        description="Performance period end date",
    ),
    benchmark: str | None = Query(
        default=None,
        description="Benchmark ticker for comparison (e.g., '069500' for KODEX 200)",
        min_length=6,
        max_length=6,
    ),
) -> PerformanceMetrics:
    """Get portfolio performance metrics.

    Returns comprehensive performance statistics including:
    - Returns (daily, weekly, monthly, YTD, total)
    - Risk metrics (Sharpe, Sortino, volatility, beta, alpha)
    - Drawdown analysis
    - Win rate and profit factor

    Placeholder: total return is 0 and every other metric is None.

    Args:
        db: Async DB session, or None when the database is not configured (unused).
        current_user: Authenticated user (mock placeholder; unused).
        date_from: Period start; echoed as ``period_start``.
        date_to: Period end; echoed as ``period_end``.
        benchmark: Six-digit KRX benchmark code (unused).

    Returns:
        Performance metrics for the requested period.
    """
    # TODO: Implement actual performance calculation
    return PerformanceMetrics(
        total_return=Decimal("0"),
        total_return_pct=0.0,
        daily_return_pct=None,
        weekly_return_pct=None,
        monthly_return_pct=None,
        ytd_return_pct=None,
        sharpe_ratio=None,
        sortino_ratio=None,
        max_drawdown=None,
        max_drawdown_duration=None,
        volatility=None,
        beta=None,
        alpha=None,
        win_rate=None,
        profit_factor=None,
        calmar_ratio=None,
        period_start=date_from,
        period_end=date_to,
    )


@router.post(
    "/positions/{ticker}/close",
    response_model=ClosePositionResponse,
    summary="Close a position",
    description="Close all or part of an open position for a given ticker.",
)
async def close_position(
    ticker: str,
    request: ClosePositionRequest,
    db: DbSessionDep,
    current_user: CurrentUserDep,
    correlation_id: CorrelationIdDep,
) -> ClosePositionResponse:
    """Close a position for the given ticker.

    If quantity is not specified, closes the entire position.
    If quantity is specified, partially closes the position.

    Placeholder: after ticker validation, every ticker is reported as having no open position.

    Args:
        ticker: Six-digit KRX code from the path.
        request: Optional quantity and limit price.
        db: Async DB session, or None when the database is not configured (unused).
        current_user: Authenticated user (mock placeholder; unused).
        correlation_id: Request correlation ID set by middleware (unused).

    Returns:
        Never returns; see Raises.

    Raises:
        HTTPException: 400 when the ticker is not a valid KRX code, otherwise 404.
    """
    # Validate ticker format (KRX 6-digit numeric code, e.g. "005930")
    try:
        ticker = Ticker(value=ticker).value
    except ValidationError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid ticker format. Must be a 6-digit KRX code (e.g. '005930').",
        ) from exc

    # TODO: Implement actual position lookup and closing
    raise HTTPException(
        status_code=404,
        detail=f"No open position found for {ticker}",
    )
