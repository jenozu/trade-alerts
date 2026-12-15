"""Typed boundary projections. Engine-owned snapshots remain exact JSON.

No financial computation or strategy interpretation belongs here.
"""
from typing import Literal,Optional
from pydantic import BaseModel

Category=Literal["actual","hypothetical","replay"]
Frame=Literal["1m","5m","15m","30m","1h","4h"]

class Projection(BaseModel):
    class Config:
        extra="allow"

class FillProjection(Projection):
    fill_id:str
    side:Literal["buy","sell"]
    executed_at:str
    price:str
    quantity:int
    commission:Optional[str]
    fees:Optional[str]

class TradeMetrics(Projection):
    status:Literal["closed","open","unexecuted"]
    currency:Literal["USD"]
    entry_at:Optional[str]
    exit_at:Optional[str]
    open_quantity:int
    peak_position_quantity:int
    gross_realized_usd:Optional[str]
    net_realized_usd:Optional[str]
    initial_planned_risk_usd:Optional[str]
    realized_net_r:Optional[str]
    realized_gross_r:Optional[str]

class TradeProjection(Projection):
    trade_id:str
    category:Category
    instrument:dict
    direction:Literal["long","short"]
    plan:dict
    fills:list[FillProjection]
    notes:list[dict]
    stops:list[dict]
    decisions:dict
    corrections:list[dict]
    metrics:TradeMetrics

class JournalPage(Projection):
    total:int
    offset:int
    items:list[TradeProjection]

class JournalDetail(Projection):
    trade:TradeProjection
    history:list[dict]
    decision_snapshots:dict[str,Optional[dict]]

class MetricProjection(Projection):
    value:Optional[str]
    known_count:int
    sample_size:int
    known_sum:Optional[str]

class AnalyticsSummary(Projection):
    trade_count:int
    closed_count:int
    gross:MetricProjection
    net:MetricProjection
    commissions:MetricProjection
    fees:MetricProjection
    net_outcomes:dict
    net_equity:dict
    execution_checks:dict
    execution_consistency:dict
    small_sample:bool

class AnalyticsReport(Projection):
    category:Category
    cutoff_utc:str
    summary:AnalyticsSummary
    rows:list[dict]
    row_count:int
    groups:list[dict]
    limitations:list[str]

class AnalyticsProjection(Projection):
    report:AnalyticsReport
    series:dict

class ReplayProjection(Projection):
    session_id:str
    instrument:dict
    cursor_utc:str
    through_sequence:int
    mode:Literal["blind","guided","review"]
    timeframe:Frame
    playing:bool
    speed:float
    candles:list[dict]
    analysis:Optional[dict]
    assisted:bool
    hindsight_exposed:bool
    data_exhausted:bool
    terminal:bool
    missing_intervals:list
    feed_interruptions:list
    recovery_gaps:list
