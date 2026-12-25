#   AUTO-MAS: A Multi-Script, Multi-Config Management and Automation Software
#   Copyright © 2025-2026 AUTO-MAS Team

#   This file is part of AUTO-MAS.

#   AUTO-MAS is free software: you can redistribute it and/or modify
#   it under the terms of the GNU Affero General Public License as
#   published by the Free Software Foundation, either version 3 of
#   the License, or (at your option) any later version.

#   AUTO-MAS is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See
#   the GNU Affero General Public License for more details.

#   You should have received a copy of the GNU Affero General Public License
#   along with AUTO-MAS. If not, see <https://www.gnu.org/licenses/>.

#   Contact: DLmaster_361@163.com

"""通过当前专项绑定的解析器调用 MaaFW 基础服务。"""

from maafw_interface.host.services import ServiceClient, ServiceSlot

PLUGIN_ID = "maafw_adapter"
SLOT = ServiceSlot(PLUGIN_ID)

# 编辑页（托管页、引导页）用的项目服务，由 maafw_project_update 0.6.0 起提供。
PROJECT_STATUS = "maafw.project.v2.status"
PROJECT_IMPORT = "maafw.project.v2.import"
ENV_PREPARE = "maafw.runtime.v2.prepare"
UPDATE_MANUAL = "maafw.update.v2.manual"
UPDATE_JOB = "maafw.update.v2.manual_job"
UPDATE_CDK = "maafw.update.v2.mirror_cdk"


def client(caller: str = "") -> ServiceClient:
    """经 :data:`SLOT` 调服务的客户端（每次调用都现取服务）；``caller`` 只进后端 debug 日志。"""

    return ServiceClient(SLOT, caller=caller)
