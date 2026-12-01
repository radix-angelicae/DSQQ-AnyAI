"""第 3 页的个性化：写进配置包副本；再生成导入工具要的回答文件。"""
import json
from pathlib import Path

from fileio import atomic_write_text

DEFAULT_NAME = "小Q"  # 通用安装包：默认机器人名，不绑定任何具体角色
DEFAULT_INSTALL_MEMES = False  # 表情包默认不装：几百张图不进 exe，也不在安装时下载
DEFAULT_MEME_PROBABILITY = 35  # 开启表情包时按概率被动发图
VOICE_PRESETS = [
    ("甜妹", "一个憨萌软糯的小女生，声音甜甜的、有点奶，十几岁的感觉，嘴馋爱撒娇，带一点小傲娇"),
    ("御姐", "二十多岁的成熟女生，声音低一点、慵懒有磁性，说话不紧不慢，偶尔带点调侃"),
    ("元气少年", "十几岁的阳光男生，声音清亮有活力，说话快、爱笑，有点小得意"),
]
PERSONA = Path("persona") / "QQBotAI.md"
PACK_JSON = Path("settings") / "pack.json"


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def apply_local_features(pack_dir: Path, *, meme_llm: bool = False,
                         install_memes: bool = DEFAULT_INSTALL_MEMES) -> list[str]:
    """按向导里的开关改配置包，返回实际改动过的插件名列表。幂等。

    meme_llm 默认 False：meme_manager 的 send_meme 是 LLM 工具，AstrBot 的
    tool_loop_agent_runner 会在「先发模型文字 → 执行工具 → 工具结果回灌」
    之后再生成一条，日志里就是两条 Prepare to send，QQ 上看着像重复回复；
    本地 7B 还会因此每轮多跑一整次推理。关掉后表情包仍走概率被动发送
    （前提是 install_memes 已开启），定时提醒 / 改签名工具不受影响。

    install_memes 默认 False：一套表情包都没有时，把
    generation.emotion.probability 设为 0，避免 meme_manager 每轮去空资源池
    找图、报「资源未安装」类的错；开启时恢复默认 35。
    """
    path = pack_dir / PACK_JSON
    pack = _read_json(path)
    changed = []
    for plugin in pack.get("plugins", []):
        if not isinstance(plugin, dict) or plugin.get("name") != "meme_manager":
            continue
        conf = plugin.setdefault("config", {})
        touched = False
        want_llm = bool(meme_llm)
        if conf.get("generation.emotion.llm.enabled") != want_llm:
            conf["generation.emotion.llm.enabled"] = want_llm
            touched = True
        want_prob = DEFAULT_MEME_PROBABILITY if install_memes else 0
        if conf.get("generation.emotion.probability") != want_prob:
            conf["generation.emotion.probability"] = want_prob
            touched = True
        if touched:
            changed.append("meme_manager")
    if changed:
        atomic_write_text(path, json.dumps(pack, ensure_ascii=False, indent=2))
    return changed


def default_profile(pack_dir: Path, *, install_memes: bool = DEFAULT_INSTALL_MEMES) -> dict:
    pack = _read_json(pack_dir / PACK_JSON)
    return {
        "name": DEFAULT_NAME,
        "persona": (pack_dir / PERSONA).read_text(encoding="utf-8-sig"),
        "voice": pack["voice"]["doubao"]["persona"],
        # 默认不装表情包；只有在向导里明确开启安装，勾选框才默认全选
        "memes": {m["id"]: bool(install_memes) for m in pack["meme_packs"]},
    }


def fix_plugin_imports(astrbot_data: Path) -> None:
    """补上游插件漏打包的文件。

    astrbot_plugin_group_chat_plus 1.2.3 的 private_chat 子包写着 from ._session_guard import …，
    但发行包里那个目录只有 private_chat_session_guard.py（内容和 utils/_session_guard.py 一样），
    于是整个插件每次启动都加载失败。补一个转手文件就行，不改人家的代码。
    """
    utils = Path(astrbot_data) / "plugins" / "astrbot_plugin_group_chat_plus" / "private_chat" / "private_chat_utils"
    src, shim = utils / "private_chat_session_guard.py", utils / "_session_guard.py"
    if src.exists() and not shim.exists():
        shim.write_text("from .private_chat_session_guard import *  # 上游少打包了这个文件，见 fix_plugin_imports\n",
                        encoding="utf-8")


def validate_profile(profile: dict, *, install_memes: bool = DEFAULT_INSTALL_MEMES) -> str | None:
    if not str(profile.get("name") or "").strip():
        return "给她起个名字吧"
    if len(str(profile.get("name")).strip()) > 20:
        return "名字太长了，20 个字以内"
    if not str(profile.get("persona") or "").strip():
        return "性格描述不能是空的"
    if not str(profile.get("voice") or "").strip():
        return "声音描述不能是空的"
    # 表情包默认不装，此时 memes 全 False 是正常的，绝不能报「至少留一套」。
    # 只有用户明确开启安装，才要求至少勾一套（否则装了插件却一套图都没有）。
    if install_memes and not any((profile.get("memes") or {}).values()):
        return "表情包至少留一套"
    return None


def apply_profile(pack_dir: Path, profile: dict, *,
                  install_memes: bool = DEFAULT_INSTALL_MEMES) -> None:
    if err := validate_profile(profile, install_memes=install_memes):
        raise ValueError(err)
    name = profile["name"].strip()
    voice = profile["voice"].strip()
    persona = profile["persona"].strip()
    memes = profile.get("memes") or {}

    persona = persona.replace(DEFAULT_NAME, name)
    if "{OWNER_QQ}" not in persona:
        # 导入工具靠这个占位写入主人 QQ；用户删了就补回来，不然她认不出主人
        persona += "\n\n主人的 QQ 号是 {OWNER_QQ}。消息里的 User ID 是这个号，才是主人本人。"
    pack = _read_json(pack_dir / PACK_JSON)
    pack["voice"]["doubao"]["persona"] = voice
    first = True
    for m in pack["meme_packs"]:
        # 默认不装：所有套都关掉，导入工具也不会去检测/下载资源
        m["use"] = bool(install_memes and memes.get(m["id"], False))
        # 主套必须是开着的那一套（导入工具把 default 那套设为默认规则的第一套）
        m["default"] = m["use"] and first
        first = first and not m["use"]
    atomic_write_text(pack_dir / PERSONA, persona + "\n", backup=True)
    atomic_write_text(pack_dir / PACK_JSON, json.dumps(pack, ensure_ascii=False, indent=2), backup=True)


def write_answers(path: Path, *, base_url: str, username: str, password: str, owner_qq: str,
                  secrets_dir: Path, sf_key: str, app_id: str, token: str,
                  memory: str = "2", voice: str = "3", platform: str = "napcat",
                  install_memes: bool = DEFAULT_INSTALL_MEMES) -> None:
    """密码和 key 写成单独的小文件（导入工具的 *_file 用法），回答文件本身不含明文。调用方用完删 secrets_dir。"""
    secrets_dir.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, value in (("password", password), ("siliconflow_key", sf_key), ("volc_access_token", token)):
        f = secrets_dir / f"{name}.txt"
        atomic_write_text(f, value)
        files[f"{name}_file"] = str(f)
    answers = {"base_url": base_url, "username": username, "owner_qq": owner_qq,
               "memory": memory, "voice": voice, "platform": platform, "volc_app_id": app_id,
               "install_memes": bool(install_memes), **files}
    atomic_write_text(path, json.dumps(answers, ensure_ascii=False, indent=2))
