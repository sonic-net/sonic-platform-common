#
# SPDX-FileCopyrightText: NVIDIA CORPORATION & AFFILIATES
# Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

"""NVIDIA CPO ELS code maps: NVIDIA-specific overrides on top of ElsfpCodes."""
from ..public.elsfp import ElsfpCodes


class NvidiaCpoElsCodes(ElsfpCodes):
    # NVIDIA meanings of the vendor specific lane fault/warning codes (page 1Ah
    # bytes 212-219); codes 13-15 stay vendor specific.
    LANE_FAULT_CODE = {
        **ElsfpCodes.LANE_FAULT_CODE,
        9: 'Ramping timeout failure',
        10: 'TEC control loop failure',
        11: 'Fiber check failure',
        12: 'Laser tune failure',
    }

    LANE_WARNING_CODE = {
        **ElsfpCodes.LANE_WARNING_CODE,
        9: 'Ramping timeout warning',
        10: 'TEC control loop warning',
        11: 'Fiber check warning',
        12: 'Laser tune warning',
    }
