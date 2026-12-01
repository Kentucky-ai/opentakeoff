"""A bounded analysis failure is actionable evidence, never a silent zero."""
FALLBACKS={
    'detect_rooms':'Narrow the region, trace_room at each missing label, then draw unresolved rooms manually.',
    'trace_room':'Try another clicked seed, then draw the room manually.',
    'trace_line':'Trace shorter segments through the intended line, then draw unresolved segments manually.',
    'symbol_sweep':'Marquee a complete legend symbol or user-picked example, then count unresolved instances manually.',
}


def from_exception(tool,error):
    message=str(error.detail)[:600]
    text=message.lower()
    reason=('timeout' if 'timed out' in text or 'timeout' in text else
            'memory_limit' if 'memory' in text else
            'hatch_filtered_at_seed' if 'hatch-filtered' in text else
            'no_line_at_seed' if 'no drawn line' in text else
            'no_scale' if any(word in text for word in ('calibrat','scale','units_per_px')) else
            'raster_only' if 'scan' in text or 'no vector linework' in text else
            'region_too_large' if any(word in text for word in ('too large','truncated','work cap')) else
            'no_closed_boundary' if any(word in text for word in ('enclos','boundary','escaped','leak')) else
            'symbol_not_in_legend' if tool=='symbol_sweep' and any(word in text for word in ('seed','symbol','legend')) else
            'engine_unavailable' if error.status_code==503 else 'analysis_failed')
    next_step=FALLBACKS[tool]
    if reason=='no_scale':next_step='Calibrate the sheet or viewport before using quantities. '+next_step
    return dict(partial=True,reason=reason,message=message,next=next_step,
                coverage={'complete':False,'analyzed_fraction':None,'absence_claimed':False})
