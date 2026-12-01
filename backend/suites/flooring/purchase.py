"""Supplier-stated purchase calculations; no product data or default yields."""
import math
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator, field_validator


class PurchaseCalculation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    mode: Literal['measure', 'coverage', 'yield', 'cove']
    basis: Literal['area_sf', 'wall_sf', 'perimeter_lf', 'seam_lf', 'manual']
    unit: str = Field(min_length=1, max_length=24)
    tile_sku_id: str = Field(default='', max_length=120)
    terrazzo_part: Literal['complete_system', 'binder', 'aggregate', 'other_component'] | None = None
    area_fraction: float = Field(default=1, gt=0, le=1, allow_inf_nan=False)
    manual_measure_unit: Literal['sf', 'lf'] | None = None
    original_unit: str = Field(default='', max_length=24)
    source_ref: str = Field(min_length=1, max_length=500)
    coverage_per_unit: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    coats: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    depth_in: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    yield_cf: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    units_per_batch: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    height_in: float | None = Field(default=None, gt=0, allow_inf_nan=False)

    @field_validator('coverage_per_unit', 'coats', 'depth_in', 'yield_cf', 'units_per_batch', 'height_in', 'area_fraction', mode='before')
    @classmethod
    def explicit_number(cls, value):
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))):
            raise ValueError('enter an explicit numeric supplier input')
        return value

    @field_validator('unit', 'source_ref')
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError('a purchase unit and source reference are required')
        return value.strip()

    @model_validator(mode='after')
    def complete(self):
        if self.area_fraction != 1 and self.basis not in ('area_sf', 'wall_sf'):
            raise ValueError('partial treatment requires a measured area')
        if self.tile_sku_id and (self.mode not in ('measure', 'coverage') or self.basis not in ('area_sf', 'wall_sf') or self.area_fraction != 1):
            raise ValueError('a tile SKU needs its whole layout in measured units or quoted packs')
        if self.basis == 'manual' and not self.manual_measure_unit:
            raise ValueError('state whether the manual measured quantity is SF or LF')
        if self.mode == 'cove' and self.basis == 'manual' and self.manual_measure_unit != 'lf':
            raise ValueError('cove requires manual LF')
        if self.mode == 'measure':
            allowed = {'area_sf': {'sf', 'sy', 'm2'}, 'wall_sf': {'sf', 'sy', 'm2'}, 'perimeter_lf': {'lf', 'm'}, 'seam_lf': {'lf', 'm'}}
            basis = ('area_sf' if self.manual_measure_unit == 'sf' else 'perimeter_lf') if self.basis == 'manual' else self.basis
            if self.unit.lower() not in allowed.get(basis, set()):
                raise ValueError('measured units must agree with the selected area or length')
            return self
        if self.mode == 'yield':
            if self.basis not in ('area_sf', 'wall_sf') or not all((self.depth_in, self.yield_cf, self.units_per_batch)):
                raise ValueError('yield needs measured area, thickness, batch yield and purchase units per batch')
        elif self.mode == 'cove':
            if self.basis not in ('perimeter_lf', 'manual') or not all((self.height_in, self.coats, self.coverage_per_unit)):
                raise ValueError('cove needs measured/stated cove LF, height, coats and square-foot coverage')
        elif not self.coverage_per_unit or not self.coats:
            raise ValueError('coverage and number of coats are required')
        if not math.isfinite(self.coverage()) or self.coverage() <= 0:
            raise ValueError('supplier inputs must produce finite positive coverage')
        return self

    def coverage(self):
        if self.mode == "measure":
            return None
        if self.mode == 'yield':
            return self.yield_cf * 12 / self.depth_in / self.units_per_batch / self.area_fraction
        coverage = self.coverage_per_unit / self.coats / self.area_fraction
        return coverage * 12 / self.height_in if self.mode == 'cove' else coverage

    def explanation(self):
        if self.mode == 'measure':
            return f'Measured purchase unit: {self.unit}, treats {self.area_fraction * 100:g}% of measured area, no package rounding. Source: {self.source_ref}'
        if self.mode == 'yield':
            text = f'{self.yield_cf:g} CF per batch at {self.depth_in:g} in, {self.units_per_batch:g} {self.unit} per batch'
        elif self.mode == 'cove':
            text = f'{self.height_in:g} in cove face, {self.coverage_per_unit:g} SF/{self.unit}, {self.coats:g} coat(s)'
        else:
            text = f'{self.coverage_per_unit:g} basis units/{self.unit}, {self.coats:g} coat(s)'
        text += f'; treats {self.area_fraction * 100:g}% of measured area' if self.area_fraction != 1 else ''
        return f'Stated purchase inputs: {text}; coverage {self.coverage():.12g} basis units/{self.unit}. Source: {self.source_ref}'
