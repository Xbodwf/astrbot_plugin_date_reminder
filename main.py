import json
import os
from datetime import date

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from astrbot.api import logger
from astrbot.api.event import filter
from astrbot.api.star import Context, Star
from astrbot.api import AstrBotConfig
from astrbot.core.message.components import Plain
from astrbot.core.message.message_event_result import MessageChain
from astrbot.core.star.star_tools import StarTools


class DateReminderPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        self.scheduler = AsyncIOScheduler()

    async def initialize(self):
        self._load_defaults()

        remind_time = self.config.get("remind_time", "08:00")
        try:
            parts = remind_time.split(":")
            hour, minute = int(parts[0]), int(parts[1])
        except (ValueError, AttributeError, IndexError):
            hour, minute = 8, 0

        self.scheduler.add_job(
            self.send_reminders,
            CronTrigger(hour=hour, minute=minute),
            id="date_reminder_daily"
        )
        self.scheduler.start()
        logger.info(f"日期提醒插件已启动，每日 {hour:02d}:{minute:02d} 发送提醒")
        logger.info(f"已加载 {len(json.loads(self.config.get('reminders', '[]')))} 条提醒事项")

    def _load_defaults(self):
        try:
            reminders = json.loads(self.config.get("reminders", "[]"))
        except (json.JSONDecodeError, TypeError):
            reminders = []
        if reminders:
            return
        path = os.path.join(os.path.dirname(__file__), "default_data.json")
        if not os.path.exists(path):
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                defaults = json.load(f)
            self.config["reminders"] = json.dumps(defaults, ensure_ascii=False)
            logger.info(f"已加载默认提醒配置，共 {len(defaults)} 条")
        except Exception as e:
            logger.error(f"加载默认配置失败: {e}")

    async def terminate(self):
        self.scheduler.shutdown()

    @filter.command("remind")
    async def test_remind(self, event):
        try:
            result = await self.send_reminders(test_mode=True)
            yield event.plain_result(result)
        except Exception as e:
            yield event.plain_result(f"执行失败: {e}")

    async def send_reminders(self, test_mode=False):
        today = date.today()
        try:
            reminders = json.loads(self.config.get("reminders", "[]"))
        except (json.JSONDecodeError, TypeError) as e:
            msg = f"提醒事项配置解析失败: {e}"
            logger.error(msg)
            return msg

        if not reminders:
            return "没有配置提醒事项"

        groups = self.config.get("group_ids", [])
        if not groups:
            return "未配置目标群聊"

        today_messages = []
        for reminder in reminders:
            name = reminder.get("name", "").strip()
            start_str = reminder.get("start", "").strip()
            end_str = reminder.get("end", "").strip()
            if not name or not start_str or not end_str:
                continue

            start = self._parse_date(start_str, today.year)
            end = self._parse_date(end_str, today.year)
            if start is None or end is None:
                continue

            if start <= today <= end:
                day_num = (today - start).days + 1
                total = (end - start).days + 1
                today_messages.append(f"{name}第{day_num}天（共{total}天）")

        if not today_messages:
            return "今日暂无提醒事项"

        message_text = "今日行程\n" + "\n".join("+" + m for m in today_messages)

        if test_mode:
            groups_info = "、".join(str(g) for g in groups)
            return f"将向群({groups_info})发送:\n{message_text}"

        for group_id in groups:
            gid = str(group_id).strip()
            if not gid:
                continue
            try:
                await StarTools.send_message_by_id(
                    type="GroupMessage",
                    id=gid,
                    message_chain=MessageChain([Plain(message_text)]),
                    platform="aiocqhttp"
                )
                logger.info(f"已向群 {gid} 发送提醒: {message_text}")
            except Exception as e:
                logger.error(f"向群 {gid} 发送提醒失败: {e}")

        return f"提醒已发送到 {len(groups)} 个群"

    @staticmethod
    def _parse_date(date_str: str, year: int):
        try:
            if "." in date_str:
                parts = date_str.split(".")
                month, day = int(parts[0]), int(parts[1])
                return date(year, month, day)
            return date.fromisoformat(date_str)
        except (ValueError, IndexError):
            logger.error(f"日期格式解析失败: {date_str}")
            return None
