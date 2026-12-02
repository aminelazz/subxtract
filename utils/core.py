"""Utils functions for the bot."""

import asyncio
import os
import re
from pathlib import Path

import requests
from interactions import File
from interactions import Message, SlashContext

from config import DISCORD_TOKEN, APP_ID, EXTRACT_DIR, TUNNEL_URL_FILE
from utils import aria2_service, file_utils, mkv_service, upload
from utils.controller import extraction_cancel_event
from utils.logger import get_logger

def get_download_status_message(status: aria2_service.DownloadStatus, gid: str) -> str:
    """Generates a status message for a download."""
    return (
        f"┏**{status.name}**\n"
        f"┠**GID:** `{gid}`\n"
        f"┠**Status:** {status.status}\n"
        f"┠**Progress:** {status.progress}\n"
        f"┠**Processed:** {status.downloaded_size} of {status.total_size}\n"
        f"┠**Speed:** {status.speed}\n"
        f"┠**ETA:** {status.eta}\n"
        f"┠**Seeders:** {status.seeders}\n"
        f"┖**Total Files:** {status.num_selected_files}"
    )

def remove_duplicates_preserve_order(links: list[str]) -> list[str]:
    """Removes duplicate links while preserving the original order."""
    unique_links = []
    for link in links:
        if link.strip() not in unique_links:
            unique_links.append(link.strip())
    return unique_links

def get_merge_commands(
        files: list[Path],
        file_name: str
    ) -> str:
    """Generates commands for merging zip files."""
    separated_by_plus_sign = " + ".join([f'"{os.path.basename(file)}"' for file in files])
    separated_by_space = " ".join([f'"{os.path.basename(file)}"' for file in files])

    windows_command = f'copy /b {separated_by_plus_sign} "{file_name}.zip"'
    unix_command = f'cat {separated_by_space} > "{file_name}.zip"'

    return (
        f"To merge the {file_name} into a single zip file, use the following commands:\n"
        f"Windows:\n{windows_command}\n\n"
        f"Linux/Unix:\n{unix_command}"
    )

# Get Bot infos
def get_bot_infos():
    """Get bot informations through GET request"""
    bot_token = DISCORD_TOKEN
    app_id = APP_ID

    # URL to make the GET request to
    url = f"https://discord.com/api/v9/applications/{app_id}"

    # Construct the headers with the authorization token
    headers = {
        "Authorization": f"Bot {bot_token}"
    }

    # Perform the GET request with the headers
    response = requests.get(url, headers=headers, timeout=20).json()

    return response

# Get commands
def get_commands():
    """Get commands through GET request"""
    bot_token = DISCORD_TOKEN
    app_id = APP_ID

    # URL to make the GET request to
    url = f"https://discord.com/api/v9/applications/{app_id}/commands"

    # Construct the headers with the authorization token
    headers = {
        "Authorization": f"Bot {bot_token}"
    }

    # Perform the GET request with the headers
    response = requests.get(url, headers=headers, timeout=20).json()

    return response

# Check if the command has been run in the allowed channel
async def is_allowed_channel(ctx: SlashContext) -> bool:
    """Checks if the command is run in an allowed channel."""
    guild_id = str(ctx.guild_id)
    channel_id = str(ctx.channel_id)
    allowed_channels_data = file_utils.load_allowed_channels()
    if allowed_channels_data is None:
        return False  # If no allowed channels file, disallow by default

    guild_obj = next(
        (g for g in allowed_channels_data.allowed_channels if g.guild == guild_id),
        None
    )
    if guild_obj is not None:
        return channel_id in guild_obj.channels
    return False

def get_nyaa_torrent_link(url: str) -> str | None:
    """Gets the direct torrent link from a nyaa.si URL."""
    # Configure logging
    logger = get_logger("core.get_nyaa_torrent_link")

    if "nyaa.si" not in url:
        return None

    try:
        match = re.match(r"https?://nyaa\.si/view/(?P<id>\d+)", url)
        if match:
            torrent_id = match.group("id")
            logger.info("Successfully got torrent link from nyaa.si: %s", url)
            return f"https://nyaa.si/download/{torrent_id}.torrent"
    except re.error as e:
        logger.error("An error occurred while fetching torrent link from nyaa.si: %s", e)
        return None
    except Exception as e: # Catch-all for unexpected errors
        logger.error("An unexpected error occurred while fetching torrent link from nyaa.si: %s", e)
        return None

    return None

def get_tunnel_url() -> str | None:
    """Read and validate the public web interface URL from the shared data file."""
    logger = get_logger("core.get_tunnel_url")
    tunnel_file = Path(TUNNEL_URL_FILE)
    if not tunnel_file.is_file():
        logger.error("Cloudflare tunnel URL file does not exist: %s", tunnel_file)
        return None

    url = tunnel_file.read_text(encoding="utf-8").strip().rstrip("/")
    if not re.match(r"^https://[A-Za-z0-9.-]+(?::\d+)?(?:/.*)?$", url):
        logger.error("Cloudflare tunnel URL file contains an invalid URL.")
        return None
    return url

async def download_file(
    gid: str,
    ctx: SlashContext,
    message: Message,
    check_size: bool = True,
) -> bool | None:
    """Downloads a file and tracks its progress."""
    # Configure logging
    logger = get_logger("core.download_file")

    file_utils.save_current_dl(gid=gid, user_id=str(ctx.author.id), guild_id=str(ctx.guild_id))
    try:
        progress = aria2_service.track_progress(gid)
        status = await asyncio.to_thread(next, progress, None)
        if status is None:
            return True

        # Check for file size limit (Increased to 35 GB)
        if check_size and status.total_size_bytes > 35 * 1024 * 1024 * 1024: # More than 35 GB
            await asyncio.to_thread(aria2_service.remove_all_downloads, force=True)
            file_utils.clear_current_dl()
            file_utils.clear_temp()
            await message.edit(
                content="Error: The file size exceeds 35GB. Please download smaller files."
            )
            logger.error("The file size exceeds 35GB for GID: %s", gid)
            return False

        # Check for errors in status
        if status.status == "error":
            await message.edit(
                content=f"Download error: {status.error if status.error else 'Unknown error occurred.'}"
            )
            logger.error("Download error: %s", status.error if status.error else 'Unknown error occurred.')
            await asyncio.to_thread(aria2_service.remove_all_downloads, force=True)
            file_utils.clear_current_dl()
            file_utils.clear_temp()
            return False
        await message.edit(
            content=get_download_status_message(status, gid)
        )
        if status.status == "complete":
            logger.info("Download completed successfully.")
            await message.edit(
                content="Download completed successfully!"
            )
            return True
        await asyncio.sleep(2)
    except Exception as e:
        await ctx.send(f"An error occurred while tracking progress: {e}")
        logger.error("An error occurred while tracking progress: %s", e)
        await asyncio.to_thread(aria2_service.remove_all_downloads, force=True)
        file_utils.clear_current_dl()
        file_utils.clear_temp()
        return False


def _extract_single_mkv(
    file: str,
    workdir: Path,
    extraction_type: str,
) -> tuple[
    mkv_service.MKVExtractReturnType | None,
    mkv_service.MKVExtractReturnType | None,
    mkv_service.MKVExtractReturnType | None,
    mkv_service.MKVExtractReturnType | None,
]:
    """Runs synchronous MediaInfo and MKV extraction steps for a single MKV file."""
    mkv_service_class = mkv_service.MKVService()

    extracted_subs = None
    extracted_attachments = None
    extracted_audio = None
    chapters = None

    # Always save mediainfo
    mediainfo = mkv_service_class.get_mediainfo(file)
    if mediainfo:
        file_utils.save_file_to_extract_dir(
            content=mediainfo.encode("utf-8"),
            file_name="mediainfo.txt",
            path=workdir,
        )

    info = mkv_service_class.get_mkv_formatted_info(file)
    if not info:
        return extracted_subs, extracted_attachments, extracted_audio, chapters

    # Extract based on type
    if extraction_type in ["subtitles", "all", "all_without_audio"]:
        extracted_subs = mkv_service_class.extract_subtitles(
            file_path=file,
            output_dir=workdir / "subtitles",
            info=info,
        )

    if extraction_type in ["attachments", "all", "all_without_audio"]:
        extracted_attachments = mkv_service_class.extract_attachments(
            file_path=file,
            output_dir=workdir / "attachments",
            info=info,
        )

    if extraction_type in ["chapters", "all", "all_without_audio"]:
        chapters = mkv_service_class.extract_chapters(
            file_path=file,
            output_dir=workdir,
            info=info,
        )

    if extraction_type in ["audio", "all"]:
        extracted_audio = mkv_service_class.extract_audio(
            file_path=file,
            output_dir=workdir / "audio",
            info=info,
        )

    return extracted_subs, extracted_attachments, extracted_audio, chapters


async def extract_and_upload(
        gid: str,
        dl_name: str,
        ctx: SlashContext,
        message: Message,
        dir_path: Path,
        extraction_type: str = "all",
        event = extraction_cancel_event
    ) -> None:
    """Extracts files from the downloaded archive based on extraction type.
    
    Args:
        gid (str): The GID of the download.
        dl_name (str): The name of the downloaded file.
        ctx (SlashContext): The context of the command.
        message (Message): The message to update.
        dir_path (Path): The path to the directory where the files are stored.
        extraction_type (str): The type of extraction to perform.
        event (asyncio.Event): The event to check for cancellation.
        
    Returns:
        None
    """

    # Configure logging
    logger = get_logger("core.extract_and_upload")

    logger.info("Starting extraction of Matroska files from download with GID: %s", gid)
    files = await asyncio.to_thread(aria2_service.get_files, gid)

    if not files or len(files) == 0:
        await ctx.send(
            "No selected Matroska files (.mkv, .mk3d, .mka) were downloaded."
        )
        logger.warning(
            "No selected downloaded Matroska files found for GID %s; extraction aborted.",
            gid,
        )
        await asyncio.to_thread(aria2_service.remove_all_downloads, force=True)
        file_utils.clear_current_dl()
        file_utils.clear_temp()
        return None

    logger.info("Found %d files for extraction in directory: %s", len(files), dir_path)

    files = [f.path for f in files]
    downloaded_file_names = [
        os.path.relpath(file_path, dir_path)
        for file_path in files
    ]

    # Chunk the files list to respect Discord's 2000-character limit
    header = "Selected downloaded files:\n"
    current_chunk = header + "```text\n"

    for file_name in downloaded_file_names:
        line = f"- {file_name}\n"
        # Check against 1990 to leave room for the closing "```"
        if len(current_chunk) + len(line) > 1990:
            current_chunk += "```"
            await ctx.send(current_chunk)
            # Reset chunk for the next message
            current_chunk = "```text\n" + line
        else:
            current_chunk += line

    # Send the final remaining chunk if it contains files
    if current_chunk not in (header + "```text\n", "```text\n"):
        current_chunk += "```"
        await ctx.send(current_chunk)

    # Send a message indicating the start of the extraction process
    message = await ctx.send(
        f"Processing {len(files)} selected downloaded Matroska file(s)."
    )

    # Perform extraction
    total_files = len(files)
    for i, file_path in enumerate(files, start=1):
        # Set up a working directory for extraction if there are multiple files
        file_name_without_ext = Path(file_path).stem
        if len(files) > 1:
            workdir = Path(EXTRACT_DIR) / dl_name / f"{i:02d}_{file_name_without_ext}"
        else:
            workdir = Path(EXTRACT_DIR) / dl_name
        workdir.mkdir(parents=True, exist_ok=True)

        # Check for cancellation
        if event.is_set():
            await asyncio.to_thread(aria2_service.remove_all_downloads, force=True)
            file_utils.clear_current_dl()
            file_utils.clear_temp()
            await ctx.send("Extraction has been cancelled.")
            logger.info("Extraction for download with GID: %s has been cancelled.", gid)
            return

        logger.info("Processing selected downloaded file (%d/%d)", i, total_files)
        logger.info("%s", Path(file_path).name)
        await message.edit(content=f"Processing selected file ({i}/{total_files})...")
        file = str(file_path)
        try:
            extracted_subs, extracted_attachments, extracted_audio, chapters = await asyncio.to_thread(
                _extract_single_mkv,
                file,
                workdir,
                extraction_type,
            )

            if not any([extracted_subs, extracted_attachments, extracted_audio, chapters]):
                logger.warning(
                    "No extractable content found in file: %s", os.path.basename(file)
                )
            else:
                logger.info(
                    "Extracted: %d subtitles, %d attachments, %d audio tracks, %s chapters from file: %s",
                    extracted_subs.count if extracted_subs else 0,
                    extracted_attachments.count if extracted_attachments else 0,
                    extracted_audio.count if extracted_audio else 0,
                    chapters.count if chapters else 0,
                    os.path.basename(file)
                )
        except Exception as e:
            await ctx.send(f"An error occurred while extracting MKV info from `{os.path.basename(file)}`: {e}")
            logger.error("An error occurred while extracting MKV info from %s: %s", os.path.basename(file), e)
            continue

    logger.info("Finished processing all files, Uploading results...")
    await message.edit(content="Uploading results...")

    # Add Parent folder to archive
    parent_folder = Path(EXTRACT_DIR) / dl_name
    zip_file_path = await asyncio.to_thread(
        file_utils.compress_directory,
        folder_path=parent_folder,
        zip_path=Path(EXTRACT_DIR) / f"{dl_name}.zip",
    )

    if zip_file_path is None:
        logger.error("Failed to create compressed archive for: %s", dl_name)
        await ctx.send(f"Error: Failed to create compressed archive for `{dl_name}`.")
        await asyncio.to_thread(aria2_service.remove_all_downloads, force=True)
        file_utils.clear_current_dl()
        file_utils.clear_temp()
        return None

    # Build the summary message
    caption = (
        f"`{dl_name} ({len(files)} file(s) processed)`\n\n"
    )

    # Upload to BUZZHEAVIER
    buzz_result = await upload.upload_file(
        message=message,
        file_path=zip_file_path,
        upload_dest="BUZZHEAVIER",  # Change to "GOFILE" if you want to use GOFILE instead
        headers=None  # Add any required headers here
    )

    # Check the result of the BUZZHEAVIER upload and update the caption accordingly
    if buzz_result.success:
        caption += f"**BUZZHEAVIER:** {buzz_result.file_url}\n\n"
    else:
        caption += f"**BUZZHEAVIER:** `{buzz_result.error_message}`\n\n"

    # Upload to GOFILE
    gofile_result = await upload.upload_file(
        message=message,
        file_path=zip_file_path,
        upload_dest="GOFILE",
        headers=None  # Add any required headers here
    )

    # Check the result of the GOFILE upload and update the caption accordingly
    if gofile_result.success:
        caption += f"**GOFILE:** {gofile_result.file_url}\n\n"
    else:
        caption += f"**GOFILE:** `{gofile_result.error_message}`\n\n"

    # Upload the zip file to Discord
    await upload_and_send_to_discord(
        ctx=ctx,
        message=message,
        caption=caption,
        zip_file_path=zip_file_path,
        dl_name=dl_name
    )

async def download_and_extract(
    ctx: SlashContext,
    url: str,
    extraction_type: str = "all",
    select: bool = False,
) -> bool:
    """Combined download and extraction process."""
    # Reset cancellation event
    extraction_cancel_event.clear()

    # Configure logging
    logger = get_logger("core.download_and_extract")

    try:
        #region Initial checks
        connection_established = await asyncio.to_thread(aria2_service.check_connection)
        if not connection_established:
            await ctx.send("Error: Unable to connect to Aria2 RPC server.")
            return False

        if file_utils.load_current_dl():
            await ctx.send("A download is already in progress. Please wait for it to finish or cancel it before starting a new one.")
            logger.warning("Download attempt rejected while another download is in progress.")
            return False
        #endregion

        # Try to get direct torrent link from nyaa.si
        torrent_link = get_nyaa_torrent_link(url)
        if torrent_link:
            url = torrent_link

        #region ---- Stage 1: Download ----
        message = await ctx.send("Starting download...")
        gid = await asyncio.to_thread(aria2_service.add_torrent, url)
        await message.edit(content=f"Added download with GID: `{gid}`")
        logger.info("Started download with GID: %s", gid)

        #region Track METADATA/DDL links progress
        status = await asyncio.to_thread(aria2_service.get_status, gid)
        while True:
            # Check for cancellation
            if extraction_cancel_event.is_set():
                await asyncio.to_thread(aria2_service.remove_all_downloads, force=True)
                file_utils.clear_current_dl()
                file_utils.clear_temp()
                await message.edit(content="Download has been cancelled.")
                logger.info("Download with GID: %s has been cancelled.", gid)
                return False
            # Check if complete
            completed = await download_file(gid, ctx, message, check_size=not select)
            if completed is True:
                break
            if completed is False:
                return False
        #endregion

        #region Verify completion
        try:
            status = await asyncio.to_thread(aria2_service.get_status, gid)
            if status.status != "complete":
                await ctx.send(f"Download failed or incomplete. Current status: {status.status}")
                logger.error("Download failed or incomplete. Current status: %s", status.status)
                await asyncio.to_thread(aria2_service.remove_all_downloads, force=True)
                file_utils.clear_current_dl()
                file_utils.clear_temp()
                return False
        except Exception as e:
            await ctx.send(f"An error occurred while verifying download: {e}")
            logger.error("An error occurred while verifying download: %s", e)
            await asyncio.to_thread(aria2_service.remove_all_downloads, force=True)
            file_utils.clear_current_dl()
            file_utils.clear_temp()
            return False
        #endregion

        #region Torrent download
        if status.followed_by_ids:
            try:
                # Check for cancellation
                if extraction_cancel_event.is_set():
                    await asyncio.to_thread(aria2_service.remove_all_downloads, force=True)
                    file_utils.clear_current_dl()
                    file_utils.clear_temp()
                    await message.edit(content="Torrent download has been cancelled.")
                    logger.info("Torrent download with GID: %s has been cancelled.", gid)
                    return False
                gid = status.followed_by_ids[0]
                await message.edit(content=f"Metadata download complete. Starting torrent download with GID: `{gid}`")
                logger.info("Metadata downloaded, starting following download with GID: %s", gid)
                if select:
                    selection_message = None
                    await asyncio.to_thread(aria2_service.pause_download, gid)
                    logger.info("Paused torrent GID %s while waiting for file selection.", gid)
                    tunnel_url = get_tunnel_url()
                    if tunnel_url is None:
                        await ctx.send(
                            "File selection was requested, but the Cloudflare tunnel URL "
                            "is unavailable. Ask an administrator to restart the tunnel."
                        )
                        logger.error(
                            "Selection requested for GID %s, but no usable tunnel URL was found.",
                            gid,
                        )
                        await asyncio.to_thread(aria2_service.remove_all_downloads, force=True)
                        file_utils.clear_current_dl()
                        file_utils.clear_temp()
                        return False
                    pin = "".join(character for character in gid if character.isdigit())[:4]
                    if len(pin) < 4:
                        await ctx.send(
                            "File selection is unavailable because aria2 returned an invalid GID."
                        )
                        logger.error("Could not generate a four-digit PIN for GID %s.", gid)
                        await asyncio.to_thread(aria2_service.remove_all_downloads, force=True)
                        file_utils.clear_current_dl()
                        file_utils.clear_temp()
                        return False
                    selection_url = (
                        f"{tunnel_url}/app/files?gid={gid}&pin={pin}"
                    )
                    selection_message = await ctx.send(
                        f"Select the torrent files before downloading:\n{selection_url}"
                    )
                    logger.info("Sent torrent file-selection URL for GID %s.", gid)
                    await message.edit(
                        content="Torrent paused. Waiting for the file selection..."
                    )
                    while True:
                        if extraction_cancel_event.is_set():
                            await asyncio.to_thread(aria2_service.remove_all_downloads, force=True)
                            file_utils.clear_current_dl()
                            file_utils.clear_temp()
                            if selection_message is not None:
                                await selection_message.delete()
                            await message.edit(content="Download has been cancelled.")
                            logger.info("Torrent selection cancelled for GID %s.", gid)
                            return False
                        torrent_status = await asyncio.to_thread(aria2_service.get_status, gid)
                        torrent_state = torrent_status.status
                        # Check if the torrent has resumed after selection
                        if torrent_state in {"active", "waiting", "complete"}:
                            break
                        if torrent_state in {"error", "removed"}:
                            if selection_message is not None:
                                await selection_message.delete()
                            await ctx.send(
                                f"Torrent could not resume after selection (status: {torrent_state})."
                            )
                            logger.error(
                                "Torrent GID %s failed to resume after selection; status: %s",
                                gid,
                                torrent_state,
                            )
                            await asyncio.to_thread(aria2_service.remove_all_downloads, force=True)
                            file_utils.clear_current_dl()
                            file_utils.clear_temp()
                            return False
                        await asyncio.sleep(2)
                    if selection_message is not None:
                        try:
                            await selection_message.delete()
                            logger.info(
                                "Deleted file-selection message after aria2 confirmed GID %s status=%s.",
                                gid, torrent_state,
                            )
                        except Exception as exc:
                            logger.error(
                                "Could not delete file-selection message for GID %s: %s",
                                gid,
                                exc,
                            )
                    logger.info("File selection submitted; resumed torrent GID %s.", gid)
                status = await asyncio.to_thread(aria2_service.get_status, gid)
                #region Track Torrent progress
                while status.status != "complete":
                    # Check for cancellation
                    if extraction_cancel_event.is_set():
                        await asyncio.to_thread(aria2_service.remove_all_downloads, force=True)
                        file_utils.clear_current_dl()
                        file_utils.clear_temp()
                        await message.edit(content="Download has been cancelled.")
                        logger.info("Download with GID: %s has been cancelled.", gid)
                        return False

                    # Check if complete
                    completed = await download_file(gid, ctx, message)
                    if completed is True:
                        break
                    if completed is False:
                        return False
            #endregion
            except Exception as e:
                await ctx.send(f"An error occurred while downloading file: {e}")
                logger.error("An error occurred while downloading file: %s", e)
                await asyncio.to_thread(aria2_service.remove_all_downloads, force=True)
                file_utils.clear_current_dl()
                file_utils.clear_temp()
                return False
        #endregion

        dir_path = await asyncio.to_thread(aria2_service.wait_for_completion, gid)
        await message.edit(content=f"Download complete! Saved to `{dir_path}`", components=[])
        logger.info("Download with GID: %s completed and saved to %s", gid, dir_path)
        #endregion

        #region ---- Stage 2: Extraction ----
        dl_status = await asyncio.to_thread(aria2_service.get_status, gid)
        
        # Extract file name and cut it to 100 characters to avoid issues with long names
        dl_name = dl_status.name[:100] if dl_status else "Unknown"
        await extract_and_upload(
            gid=gid,
            dl_name=dl_name,
            ctx=ctx,
            message=message,
            dir_path=dir_path,
            extraction_type=extraction_type
        )
        return True
    except Exception as e:
        await ctx.send(f"An unexpected error occurred: {e}")
        logger.error("An unexpected error occurred: %s", e)
        return False

async def upload_and_send_to_discord(
        ctx: SlashContext,
        message: Message,
        caption: str,
        zip_file_path: Path,
        dl_name: str,
    ) -> bool:
    """Uploads files to Discord."""
    logger = get_logger("core.upload_and_send_to_discord")

    # Define the list to hold files to upload
    files_to_upload: list[Path] = []

    # Check zip file size & split if necessary
    zip_file_size = os.path.getsize(zip_file_path)
    if zip_file_size > file_utils.DISCORD_MAX_FILE_SIZE:
        logger.warning("Archive file exceeds 20 MiB, splitting...")
        try:
            # Create split zip files
            split_files = await asyncio.to_thread(
                file_utils.create_split_zip,
                zip_path=Path(zip_file_path),
                part_size=file_utils.DISCORD_MAX_FILE_SIZE,
            )

            files_to_upload.extend(split_files)

            # Build merge commands if needed
            merge_commands = f"{get_merge_commands(split_files, dl_name)}\n"
            if merge_commands:
                merge_commands_path = await asyncio.to_thread(
                    file_utils.save_file_to_extract_dir,
                    content=merge_commands.encode("utf-8"),
                    file_name="merge_commands.txt",
                )
                files_to_upload.append(merge_commands_path)

            # Batch up to 10 files to test Discord's multi-attachment upload limit.
            valid_paths = [path for path in files_to_upload if path is not None]
            valid_files = [
                File(file=path, file_name=os.path.basename(path)) for path in valid_paths
            ]
            file_chunks = [
                valid_files[index:index + 10]
                for index in range(0, len(valid_files), 10)
            ]
            
            if file_chunks:
                # Edit the initial message with the summary text and the first 10 files
                await message.edit(
                    content=caption,
                    files=file_chunks[0]
                )

                # If there are more than 10 files, send the remaining batches as new messages
                for extra_chunk in file_chunks[1:]:
                    await ctx.send(files=extra_chunk)
            else:
                # Fallback if somehow there are absolutely no files to attach
                await message.edit(content=caption)

            total_files_sent = sum(len(chunk) for chunk in file_chunks)
            logger.info("Finished upload results for: %s (Total files sent: %d)", os.path.basename(zip_file_path), total_files_sent)
            return True
        except Exception as split_ex:
            logger.error("Error splitting archive zip file: %s", split_ex)
            return False
    else:
        # If the zip file is within size limits, send it directly
        try:
            await message.edit(
                content=caption,
                files=[File(file=zip_file_path, file_name=os.path.basename(zip_file_path))]
            )
            logger.info("Finished upload results for: %s", os.path.basename(zip_file_path))
            return True
        except Exception as upload_ex:
            logger.error("Error uploading archive zip file: %s", upload_ex)
            return False
