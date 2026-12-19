"""Compact Depthwise-Separable U-Net for browser-based wall, opening, and room segmentation.

Designed for fast client-side execution via onnxruntime-web (WASM / WebGPU):
  - Input:  [B, 3, H, W] float32 in [0, 1] (H, W divisible by 16; default 512x512)
  - Output: [B, 3, H, W] float32 logits for [wall, opening, room]
  - Uses bilinear upsampling (no transposed conv checkerboard artifacts) and
    depthwise-separable convolutions (~200K params, <1 MB ONNX).
"""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F


class DSConvBlock(nn.Module):
    """Two depthwise-separable 3x3 conv + BatchNorm + ReLU6 layers."""

    def __init__(self, in_ch: int, out_ch: int) -> None:
        super().__init__()
        self.block = nn.Sequential(
            # Depthwise + pointwise 1
            nn.Conv2d(in_ch, in_ch, 3, padding=1, groups=in_ch, bias=False),
            nn.BatchNorm2d(in_ch),
            nn.ReLU6(inplace=True),
            nn.Conv2d(in_ch, out_ch, 1, bias=False),
            nn.BatchNorm2d(out_ch),
            nn.ReLU6(inplace=True),
            # Depthwise + pointwise 2
            nn.Conv2d(out_ch, out_ch, 3, padding=1, groups=out_ch, bias=False),
            nn.BatchNorm2d(out_ch),
            nn.ReLU6(inplace=True),
            nn.Conv2d(out_ch, out_ch, 1, bias=False),
            nn.BatchNorm2d(out_ch),
            nn.ReLU6(inplace=True),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.block(x)


class ScanSegUNet(nn.Module):
    """Lightweight 4-stage U-Net for scanned architectural sheets."""

    def __init__(self, in_channels: int = 3, num_classes: int = 3, base: int = 24) -> None:
        super().__init__()
        c1, c2, c3, c4 = base, base * 2, base * 4, base * 6

        self.stem = nn.Sequential(
            nn.Conv2d(in_channels, c1, 3, padding=1, bias=False),
            nn.BatchNorm2d(c1),
            nn.ReLU6(inplace=True),
            DSConvBlock(c1, c1),
        )
        self.enc2 = DSConvBlock(c1, c2)
        self.enc3 = DSConvBlock(c2, c3)
        self.bottleneck = DSConvBlock(c3, c4)

        self.pool = nn.MaxPool2d(2, 2)

        self.dec3 = DSConvBlock(c4 + c3, c3)
        self.dec2 = DSConvBlock(c3 + c2, c2)
        self.dec1 = DSConvBlock(c2 + c1, c1)

        self.head = nn.Conv2d(c1, num_classes, 1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        e1 = self.stem(x)
        e2 = self.enc2(self.pool(e1))
        e3 = self.enc3(self.pool(e2))
        b = self.bottleneck(self.pool(e3))

        d3 = F.interpolate(b, scale_factor=2.0, mode="bilinear", align_corners=False)
        d3 = self.dec3(torch.cat([d3, e3], dim=1))

        d2 = F.interpolate(d3, scale_factor=2.0, mode="bilinear", align_corners=False)
        d2 = self.dec2(torch.cat([d2, e2], dim=1))

        d1 = F.interpolate(d2, scale_factor=2.0, mode="bilinear", align_corners=False)
        d1 = self.dec1(torch.cat([d1, e1], dim=1))

        return self.head(d1)
