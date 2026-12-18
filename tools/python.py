from asyncio import Lock, get_running_loop, timeout_at
from contextlib import suppress
from json import loads
from pathlib import Path
from re import sub
from time import monotonic
from typing import Annotated

from anyio import CancelScope
from fastmcp.dependencies import CurrentAccessToken, TokenClaim
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import AccessToken
from fastmcp.tools import ToolResult, tool
from fastmcp.utilities.logging import get_logger
from fastmcp.utilities.types import Image
from mcp.types import TextContent
from microsandbox import (
    ExecEventType,
    ExecTimeoutError,
    FilesystemError,
    JobError,
    JobState,
)
from pydantic import Field
from rich.text import Text

from config import settings
from schemas.python import (
    InputFile,
    OutputFile,
    PackageList,
    RunResult,
)
from services.owui import download_file, exchange_token, upload_file
from services.sandbox import (
    KERNEL_CLIENT,
    KERNEL_CONNECTION_FILE,
    WORK_DIR,
    boot_sandbox,
    read_file,
    write_file,
)
from services.session import server_slot, use_session

logger = get_logger(__name__)


# The image is fixed for the process lifetime, so one listing serves all calls.
_packages_lock = Lock()
_packages_cache: dict[str, str] = {}


@tool(
    name="list_python_packages",
    description="List the packages preinstalled in the sandbox image.",
)
async def list_python_packages() -> PackageList:

    async with _packages_lock:

        if not _packages_cache:

            # A cancelled listing would leave its microVM running.
            with CancelScope(shield=True):
                async with server_slot(), boot_sandbox() as sandbox:
                    output = await sandbox.exec("uv", [
                        "pip", "list", "--format=json"
                    ])
                _packages_cache.update({
                    package["name"]: package["version"]
                    for package in loads(output.stdout_bytes)
                })

    return PackageList(packages=_packages_cache)


def _clip(
    stream: bytearray,
) -> str:

    limit = settings.sandbox_max_output
    # UTF-8 needs at most 4 bytes per character; the rest is never decoded.
    tail = stream[-4 * limit:]
    # Rich empties lines ending in `\r`; `!` output can even end in `\r\r\n`.
    text = sub(r"\r+\n", "\n", tail.decode(errors="replace"))
    plain = Text.from_ansi(text).plain

    if len(tail) == len(stream) and len(plain) <= limit:
        return plain

    return f"[truncated: output exceeds {limit:,} characters]\n{plain[-limit:]}"


@tool(
    name="run_python",
    description=(
        "Run `code` as the next cell in the user's Jupyter kernel, inside an "
        f"isolated microVM with working directory '{WORK_DIR}'. Variables, "
        "packages and files carry over until the session has been idle for "
        f"{settings.sandbox_idle_timeout:.0f}s, at most "
        f"{settings.sandbox_max_duration}s in total; `new_session` true means "
        "they are gone, so redo what is still needed.\n\n"
        "Each call, installs included, is killed after "
        f"{settings.sandbox_exec_timeout:.0f}s. Only the last "
        f"{settings.sandbox_max_output:,} characters of stdout and of stderr "
        "are returned, so print summaries. Exit code -1: too much output, the "
        "kernel restarted and lost its variables.\n\n"
        "Only the package index is reachable: get packages via `packages` and "
        "data via `input_files`. Files reach the user only via `output_files`, "
        "in this or a later call. Then show each by passing the `path` "
        "returned for it, not its sandbox path, to `display_file` if "
        "available; otherwise give the user the Markdown link "
        "`[name](path)`.\n\n"
        "`view_images` is costly and stays in the chat: use it only when the "
        "user asks or the task needs you to see an image, never to check "
        "plots or show images; `output_files` delivers those.\n\n"
        "First read the matching guide in /opt/guides: documents.md for "
        "PDF, Word, Excel or PowerPoint files, ocr.md for text in "
        "images or scans, image.md for removing image backgrounds, "
        "audio.md for speech or audio, audio.md and video.md for explainer "
        "videos."
    ),
    # A ToolResult return carries no schema of its own.
    output_schema=RunResult.model_json_schema(),
)
async def run_python(
    code: Annotated[str, Field(
        description="Python code; the last expression's value is printed.",
    )],
    packages: Annotated[list[str], Field(
        default_factory=list,
        description=(
            "Requirements to install; prebuilt wheels only, preinstalled "
            "ones are skipped."
        ),
    )],
    input_files: Annotated[list[InputFile], Field(
        default_factory=list,
        max_length=settings.sandbox_max_files,
        description=(
            "Files the user attached, copied in before the run. "
            "Never invent an ID."
        ),
    )],
    output_files: Annotated[list[str], Field(
        default_factory=list,
        max_length=settings.sandbox_max_files,
        description=f"Paths of files for the user, e.g. ['{WORK_DIR}/plot.png'].",
    )],
    view_images: Annotated[list[str], Field(
        default_factory=list,
        max_length=3,
        description=(
            "Images the code wrote that you must see; PNG, JPEG, GIF or WebP "
            "up to 5 MB."
        ),
    )],
    token: Annotated[AccessToken, CurrentAccessToken()],
    user_id: Annotated[str, TokenClaim("sub")],
) -> ToolResult:

    async with use_session(user_id) as session:

        owui_token = ""

        # Only file transfers need OpenWebUI.
        if input_files or output_files:
            try:
                owui_token = await exchange_token(token.token)
            except RuntimeError as error:
                raise ToolError(
                    f"Could not authorize file access in OpenWebUI. {error} "
                    "Tell the user."
                ) from error

        kernel = session.kernel

        # Boots while packages and input files arrive.
        if kernel is None or (await kernel.inspect()).state != JobState.RUNNING:
            kernel = session.kernel = await session.sandbox.exec_detached("python", [
                "-m", "ipykernel_launcher", "-f", KERNEL_CONNECTION_FILE,
                "--InteractiveShell.colors=nocolor",
                "--InteractiveShell.xmode=Plain",
                # `Out` would keep results in RAM after `del`.
                "--InteractiveShell.cache_size=0",
            ], stdin=b"")

        # Installs count against the run's limit.
        deadline = get_running_loop().time() + settings.sandbox_exec_timeout

        if packages:

            try:
                # Unlike a cancelled await, the SDK timeout also stops uv.
                installed = await session.sandbox.exec("uv", [
                    "pip", "install", "--only-binary=:all:", "--", *packages
                ], timeout=deadline - get_running_loop().time())
            except ExecTimeoutError as error:
                raise ToolError(
                    "Installing the packages timed out after "
                    f"{settings.sandbox_exec_timeout:.0f}s. Request fewer or "
                    "smaller packages."
                ) from error

            if installed.exit_code != 0:
                logger.warning("session %s: package install failed\n%s",
                    user_id, installed.stderr_text.strip())
                raise ToolError(
                    "Could not install the requested packages. "
                    "Check the package names and versions. Each package and "
                    "its dependencies must have a compatible prebuilt wheel "
                    "for the sandbox's Python version and platform; source "
                    "builds are disabled."
                )

        for input_file in input_files:

            try:
                data = await download_file(
                    file_id=input_file.id,
                    owui_token=owui_token,
                    max_size=settings.sandbox_max_file_size,
                )
            except RuntimeError as error:
                raise ToolError(
                    f"Could not fetch input file '{input_file.id}'. {error} "
                    "Check that the ID belongs to a file the user actually "
                    "attached."
                ) from error

            if len(data) > settings.sandbox_max_file_size:
                raise ToolError(
                    f"Input file '{input_file.id}' exceeds the limit of "
                    f"{settings.sandbox_max_file_size:,} bytes."
                )

            try:
                await write_file(session.sandbox, input_file.path, data)
            except (ValueError, FilesystemError) as error:
                raise ToolError(
                    f"Could not copy '{input_file.path}' into the sandbox. "
                    f"The path must be a file under {WORK_DIR}."
                ) from error

        stdout, stderr = bytearray(), bytearray()
        # Stays -1 when the run is cut short for printing too much.
        exit_code = -1
        exited = False
        started = monotonic()

        try:
            # Not the SDK's `timeout`: it ends in a plain exit event, like a crash.
            async with timeout_at(deadline):

                kernel_pid = (await kernel.inspect()).pid

                # Isolated, so files in the workdir cannot shadow its imports.
                run = await session.sandbox.exec_stream("python", [
                    "-I", "-c", KERNEL_CLIENT, KERNEL_CONNECTION_FILE, str(kernel_pid)
                ], stdin=code.encode())

                try:
                    # Caps the total output; the kill ends a flood.
                    async for event in run:

                        if event.event_type == ExecEventType.STDOUT:
                            stdout += event.data or b""
                        elif event.event_type == ExecEventType.STDERR:
                            stderr += event.data or b""
                        elif event.code is not None:
                            exit_code = event.code
                            exited = True

                        printed = len(stdout) + len(stderr)

                        if printed > settings.sandbox_max_file_size:
                            break
                finally:
                    # Ends a timed-out or flooding run; after exit, `kill` raises.
                    if not exited:
                        # Also after a client disconnect.
                        with CancelScope(shield=True):
                            await run.kill()
                            # It may still run the cell; the next call starts a new one.
                            with suppress(JobError):
                                await kernel.kill()
                        session.kernel = None

        except TimeoutError as error:
            raise ToolError(
                f"Execution timed out after "
                f"{settings.sandbox_exec_timeout:.0f}s, package installs "
                "included; the kernel restarts, so variables are lost, files "
                "remain. Make the code faster, or split the work across calls."
            ) from error

        logger.info("session %s: exit %d after %.1fs",
            user_id, exit_code, monotonic() - started)

        uploaded_files: list[OutputFile] = []
        images: list[Image] = []

        if exit_code == 0:

            for output_file_path in output_files:

                try:
                    data = await read_file(
                        session.sandbox,
                        output_file_path,
                        settings.sandbox_max_file_size,
                    )
                except (ValueError, FilesystemError) as error:
                    raise ToolError(
                        f"'{output_file_path}' cannot be returned. It must be "
                        f"a regular file under {WORK_DIR} that the code wrote, "
                        f"at most {settings.sandbox_max_file_size:,} bytes."
                    ) from error

                file_name = Path(output_file_path).name

                try:
                    file_id, download_path = await upload_file(
                        file_name=file_name,
                        data=data,
                        owui_token=owui_token,
                    )
                except RuntimeError as error:
                    raise ToolError(
                        f"Could not upload output file '{file_name}'. {error} "
                        "Fix the cause if you can and list it in "
                        "`output_files` again; otherwise tell the user."
                    ) from error

                uploaded_files.append(OutputFile(
                    id=file_id,
                    name=file_name,
                    size=len(data),
                    path=download_path,
                ))

            for image_path in view_images:

                image_format = Path(image_path).suffix[1:].lower()

                try:
                    if image_format not in ("png", "jpg", "jpeg", "gif", "webp"):
                        raise ValueError("not an image format models accept")
                    # Model APIs reject larger images.
                    data = await read_file(session.sandbox, image_path, 5 * 2**20)
                except (ValueError, FilesystemError) as error:
                    raise ToolError(
                        f"'{image_path}' cannot be viewed. It must be a PNG, "
                        f"JPEG, GIF or WebP file under {WORK_DIR} that the code "
                        "wrote, at most 5 MB."
                    ) from error

                images.append(Image(data=data, format=image_format))

    result = RunResult(
        exit_code=exit_code,
        stdout=_clip(stdout),
        stderr=_clip(stderr),
        output_files=uploaded_files,
        new_session=session.new,
    )
    session.new = False

    # One JSON text block, so clients do not append the structured copy again.
    return ToolResult(
        content=[TextContent(type="text", text=result.model_dump_json()), *images],
        structured_content=result,
    )
