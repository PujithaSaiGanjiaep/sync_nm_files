import os
import shutil
import logging
import json
import smtplib
import re
import socket
import concurrent.futures
from email.mime.text import MIMEText
from datetime import datetime, timedelta

# Setup for logging and Creates a timestamped log file
def setup_logging():
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    log_dir = os.path.join(os.getcwd(), "log")
    os.makedirs(log_dir, exist_ok=True)
    log_filename = f"sync_log_{timestamp}.log"
    log_path = os.path.join(log_dir, log_filename)
    logging.basicConfig(filename=log_path, format='%(asctime)s - %(levelname)s - %(message)s', level=logging.INFO)
    return logging.getLogger()

logger = setup_logging()

# Load configuration - Loads settings from Json
def load_config():
    config_path = os.path.join(os.getcwd(), 'sync_config1.json')
    with open(config_path) as config_file:
        return json.load(config_file)

config = load_config()

def prepare_config_with_roles(config):
    current_hostname = socket.gethostname().lower()
    logger.info(f"Detected hostname: {current_hostname}")

    def replace(core_dir):
        return core_dir.replace("servername", current_hostname)

    # Replace 'servername' in include_folders
    config["include_folders"] = [replace(p) for p in config.get("include_folders", [])]

    # Replace 'servername' in folder_with_parsing
    if "folder_with_parsing" in config:
        config["folder_with_parsing"] = replace(config["folder_with_parsing"])
    
    for path in config["include_folders"]:
        logger.info(path)

    # Replace 'servername' in server paths and archive paths
    servers = config.get("servers", [])
    logger.info(f'servers ={servers}')
    primary_server = None
    secondary_servers = []

    entry = servers[0]
    
    #for entry in servers:
    logger.info(f'entry - {entry}')
    hostnames = [name.strip().lower() for name in entry["name"].split(",")]
    logger.info(f'hostnames - {hostnames}') 
    for each_hostname in hostnames:
        logger.info(f'hostnames - {hostnames}')
        logger.info(f'each_hostname - {each_hostname}')
        if current_hostname == each_hostname:
            logger.info(f'current_hostname - {current_hostname}')        
            primary_server = {
                "hostname": current_hostname,
                "core_dir": replace(entry["core_dir"]),
                "archive_dir": replace(entry.get("archive_dir", ""))
            }
            #logger.info(f'primary_server - {primary_server}')    
        else:
            each_path = entry["core_dir"]
            each_path = each_path.replace('servername',each_hostname)

            each_archive = entry.get("archive_dir")
            each_archive = each_archive.replace('servername',each_hostname)
            
            secondary_servers.append({
               "hostname": each_hostname,
                "core_dir": each_path,
                "archive_dir": each_archive
            })   

    logger.info(f'secondary_servers all - {secondary_servers}')
    if not primary_server:
        raise ValueError(f"Current hostname '{current_hostname}' not found in config server list.")
    logger.info(f"Matching hostname against server list: {servers}")

    return config, primary_server, secondary_servers, current_hostname

include_paths = config.get("include_folders", [])
#logger.info(f'Done Executing config to get included_folders')
config, primary_server, secondaries, current_hostname = prepare_config_with_roles(config)

#logger.info(f'Done Executing prepare_config_with_roles')
sync_max_workers = config.get("sync_max_workers", len(include_paths)) #for multi threading
compare_max_workers = config.get("compare_max_workers", min(10, len(secondaries))) 

def save_sync_summary_report(summary_report, prefix="sync_summary_report"):
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    report_dir = os.path.join(os.getcwd(), "log\\sync_reports")
    os.makedirs(report_dir, exist_ok=True)
    filename = f"{prefix}_{timestamp}.json"
    report_path = os.path.join(report_dir, filename)
    with open(report_path, "w") as report_file:
        json.dump(summary_report, report_file, indent=4)
    return report_path

# Send email alert using SMTP - Sends email notifications for failures or unexpected conditions - needs to be configured
'''
def send_alert(subject, message):
    try:
        msg = MIMEText(message)
        msg['Subject'] = subject
        msg['From'] = config['email_user']
        msg['To'] = ', '.join(config['alert_recipients'])

        with smtplib.SMTP(config['smtp_server'], config['smtp_port']) as server:
            server.starttls()
            server.login(config['email_user'], config['email_pass'])
            server.sendmail(config['email_user'], config['alert_recipients'], msg.as_string())

        logger.info(f'Alert sent: {subject}')
    except Exception as e:
        logger.error(f'Failed to send alert: {str(e)}')
'''
# Archives a file to a specified path or deletes it from archive path if older than 30 days.
def archive_or_delete_file(file_path, reason, config, archive_dir=None, dry_run=False):
    archive_enabled = config.get("archive_enabled", True)
    try:
        if archive_enabled and archive_dir:
            rel_path = os.path.relpath(file_path, start=os.path.commonpath([file_path, archive_dir]))
            archive_target = os.path.join(archive_dir, rel_path)
            os.makedirs(os.path.dirname(archive_target), exist_ok=True)
            if not dry_run:
                shutil.move(file_path, archive_target)
                logger.info(f"Archived file: {file_path} to {archive_target} due to: {reason}")
        else:
            if not dry_run:
                os.remove(file_path)
                logger.info(f"Deleted file: {file_path} due to: {reason}")
    except Exception as e:
        error_message = f"Failed to archive/delete {file_path}: {str(e)}"
        logger.error(error_message)
        raise e
        #send_alert("Archive/Delete Failure", error_message)

# Archive entire folder to a location if empty and no files are left, or delete it if already exist in archive path 
def archive_entire_folder(folder_path, reason, config, archive_dir, dry_run=False):
    try:
        rel_path = os.path.relpath(folder_path, start=os.path.commonpath([folder_path, archive_dir]))
        archive_target = os.path.join(archive_dir, rel_path)
        os.makedirs(os.path.dirname(archive_target), exist_ok=True)

        # Delete existing archive folder if it already exists
        if os.path.exists(archive_target):
            if not dry_run:
                shutil.rmtree(archive_target)
                logger.info(f"Deleted existing archive folder: {archive_target} before archiving.")

        if not dry_run:
            shutil.move(folder_path, archive_target)
            logger.info(f"Archived folder: {folder_path} to {archive_target} due to: {reason}")
    except Exception as e: 
        error_message = f"Failed to archive folder {folder_path}: {str(e)}"
        logger.error(error_message)
        raise e
        #send_alert("Folder Archive Failure", error_message)

       
# Sync folder with filename parsing(EO Folders) - Syncs files with a specific timestamp pattern in their names
def sync_folder_with_parsing(folder_path, config, dry_run=False):
    #config, primary_server, secondaries, current_hostname = prepare_config_with_roles(config)
    primary_root = os.path.normpath(primary_server["core_dir"])
    rel_path = os.path.relpath(folder_path, primary_root)
    summary_report = {"skipped": [], "synced": [], "archived": [], "errors": []}

    for target in secondaries:
        server_path = target['core_dir']
        archive_dir = target.get("archive_dir")
        dest_path = os.path.join(server_path, rel_path)
        os.makedirs(dest_path, exist_ok=True)
        
        if not os.path.exists(folder_path):
            logger.info(f"Folder does not exist: {folder_path}")
        

        with os.scandir(folder_path) as entries:
            files = [entry.path for entry in entries if entry.is_file()]
            logger.info(f"Files in {folder_path}: count - {len(files)}")

        def sync_file(file_path):
            try:
                filename = os.path.basename(file_path)
                match = re.match(r"(.+?)_(\d{4}_\d{2}_\d{2}_\d{2}_\d{2}_\d{2})\.(\w+)", filename)
                if not match:
                    #logger.info(f"Skipping file {filename} in {server_path} due to unmatched pattern.")
                    return
                timestamp_str = match.group(2)
                try:
                    timestamp = datetime.strptime(timestamp_str, "%Y_%m_%d_%H_%M_%S") #Compares timestamps to decide whether to replace or skip.
                except ValueError:
                    logger.error(f"Skipping file {filename} in {server_path} due to invalid timestamp.")
                    return

                dest_file = os.path.join(dest_path, filename)
                if os.path.exists(dest_file):
                    src_mtime = os.path.getmtime(file_path)
                    dest_mtime = os.path.getmtime(dest_file)
                    if src_mtime > dest_mtime:
                        archive_or_delete_file(dest_file, "Replaced by newer source file", config, archive_dir, dry_run)
                        logger.info(f"Archiving or deleting file {dest_file} to  {archive_dir}")
                        if not dry_run:
                            shutil.copy2(file_path, dest_file)
                            logger.info(f"Replaced older file {dest_file} by syncing with {file_path}")
                            summary_report["archived"].append(dest_file)
                            summary_report["synced"].append(dest_file)
                    else:
                        #logger.info(f"Skipped {filename} in {server_path} as destination is newer or same.")
                        summary_report["skipped"].append(dest_file)
                        if dest_mtime > src_mtime:
                            logger.error(f'Unexpected Newer File in Secondary (Parsing Folder)')
                            #send_alert(
                                #"Unexpected Newer File in Secondary (Parsing Folder)",
                                #f"File '{filename}' in '{dest_file}' is newer than source '{file_path}'. Sync skipped." )

                else:
                    if not dry_run:
                        shutil.copy2(file_path, dest_file)
                        logger.info(f"Synced new file {file_path} to {dest_file}")
                        summary_report["synced"].append(dest_file)
                            
            except Exception as e:
                logger.error(f"Error syncing file {file_path}: {str(e)}")
                raise e
        
        #logger.info(f"Files found in {folder_path}: {len(files)}")

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
            #logger.info(f'Initiating sync_file for {files}')
            executor.map(sync_file, files)
    
    logger.info(f'skipped: {len(summary_report["skipped"])}')
    logger.info(f'synced: {len(summary_report["synced"])}')
    logger.info(f'archived: {len(summary_report["archived"])}')
    logger.info(f'errors: {len(summary_report["errors"])}')


    summary_report["counts"] = {
        "skipped": len(summary_report["skipped"]),
        "synced": len(summary_report["synced"]),
        "archived": len(summary_report["archived"]),
        "errors": len(summary_report["errors"])
    }
    save_sync_summary_report(summary_report)

# Syncs all files modified within a configurable time window, summary report for cross-verification
def sync_folder(folder_path, config, dry_run=False):
    #config, primary_server, secondaries, current_hostname = prepare_config_with_roles(config)
    logger.info(f'Inside sync_folder for {folder_path}')
    primary_root = os.path.normpath(primary_server["core_dir"])
    logger.info(f'primary_root {primary_root}')
    sync_window_hours = config['sync_window_hours']
    cutoff_time = datetime.now() - timedelta(hours=sync_window_hours)
    summary_report = {"skipped": [], "synced": [], "archived": [], "errors": []}

    if not os.path.exists(folder_path):
        logger.warning(f"Included folder does not exist: {folder_path}")
        return

    for root, dirs, _ in os.walk(folder_path):
        #try:
        #logger.info(f'root = {root} Inside the loop in sync_folder')
        real_root = os.path.normcase(os.path.normpath(os.path.realpath(root)))
        #logger.info(f'real_root = {real_root} Inside the loop in sync_folder')
        real_primary = os.path.normcase(os.path.normpath(os.path.realpath(primary_root)))
        #logger.info(f'real_primary = {real_primary} Inside the loop in sync_folder')
        if os.path.commonpath([real_root, real_primary]) != real_primary:
            logger.warning(f"Skipping folder {root} — not under primary root.")
            continue
        rel_path = os.path.relpath(real_root, real_primary)
        #logger.info(f'rel_path = {rel_path} Inside the loop in sync_folder - {folder_path}')
        #except Exception as e:
        #    logger.warning(f"Skipping folder {root}: {str(e)}")
        #    continue
        
        #with os.scandir(root) as entries:
        with os.scandir(folder_path) as entries:
            file_names = [entry.name for entry in entries if entry.is_file()]
            logger.info(f"Files in {folder_path}: {file_names}")

        def sync_file(file_name):
            src_file = os.path.join(folder_path, file_name)
            if not os.path.isfile(src_file):
                return

            try:
                src_mtime = os.path.getmtime(src_file)
                if archive_dir and os.path.commonpath([src_file, archive_dir]) == archive_dir:
                    logger.info(f"Since it is already archived, skipping the file: {src_file}")
                    return

                if datetime.fromtimestamp(src_mtime) < cutoff_time:
                    logger.info(f"Skipping {file_name} in {server_path} — Since the source_time {datetime.fromtimestamp(src_mtime)}older than cutoff time.{cutoff_time}")
                    summary_report["skipped"].append(src_file)
                    return
                try:  
                    line_num = 0
                    for target in secondaries:
                        line_num = 1
                        #logger.info(f'secondaries ={secondaries}')
                        server_name = target['hostname']
                        line_num = 2
                        #logger.info(f'server_name ={server_name}')
                        server_path = target['core_dir']
                        line_num = 3
                        #logger.info(f'server_path ={server_path}')
                        archive_dir = target.get("archive_dir")
                        line_num = 4
                        #logger.info(f'archive_dir ={archive_dir}')
                        dest_dir = os.path.join(server_path, rel_path)
                        line_num = 5
                        #logger.info(f'dest_dir ={dest_dir}')
                        
                        os.makedirs(dest_dir, exist_ok=True)
                        line_num = 6

                        dest_file = os.path.join(dest_dir, file_name)
                        line_num = 7
                        logger.info(f'dest_file ={dest_file}')
                        line_num = 8
                        
                        if os.path.exists(dest_file):
                            line_num = 9
                            dest_mtime = os.path.getmtime(dest_file)
                            line_num = 10
                            if src_mtime > dest_mtime:
                                line_num = 11
                                archive_or_delete_file(dest_file, "Replaced by newer source file", config, archive_dir, dry_run)
                                line_num = 12
                                
                                if not dry_run:
                                    line_num = 13
                                    shutil.copy2(src_file, dest_file)
                                    line_num = 14
                                    logger.info(f"Archived and replaced older file {dest_file}")
                                line_num = 15
                                summary_report["archived"].append(dest_file)
                                line_num = 16
                                summary_report["synced"].append(dest_file)
                                line_num = 17
                            else:
                                #logger.info(f"Destination file is newer or same for {file_name} to {server_name}. Skipping sync.")
                                line_num = 18
                                summary_report["skipped"].append(dest_file)
                                line_num = 19
                                if dest_mtime > src_mtime:
                                    line_num = 20
                                    #send_alert("Unexpected Newer File in Secondary", f"File '{file_name}' in '{dest_file}' is newer than source '{src_file}'. Sync skipped.")
                                    
                        else:
                            if not dry_run:
                                line_num = 21
                                shutil.copy2(src_file, dest_file)
                                logger.info(f"Synced new file {file_name} to {server_name} at {dest_file}")
                            line_num = 22
                            summary_report["synced"].append(dest_file)
                            line_num = 23
                except Exception as loop_err:
                    logger.error(f'Error occured inside sync_file @ {line_num} with {str(loop_err)}')
                    raise loop_err
                    
            except Exception as e:
                error_message = f"Failed to sync {file_name} to {server_name} at {dest_dir}: {str(e)}"
                logger.error(f'function sync_file Errored with {error_message}')
                #send_alert("Sync Failure", error_message)
                summary_report["errors"].append(error_message)
                raise e
            
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(20, len(file_names))) as executor:
            logger.info(f'Initiating sync_file for {file_names}')
            executor.map(sync_file, file_names)
            
    logger.info(f'skipped: {len(summary_report["skipped"])}')
    logger.info(f'synced: {len(summary_report["synced"])}')
    logger.info(f'archived: {len(summary_report["archived"])}')
    logger.info(f'errors: {len(summary_report["errors"])}')
        
        
    summary_report["counts"] = {
        "skipped": len(summary_report["skipped"]),
        "synced": len(summary_report["synced"]),
        "archived": len(summary_report["archived"]),
        "errors": len(summary_report["errors"])
    }
    save_sync_summary_report(summary_report)

# Main sync function - Runs sync operations concurrently across folders
def sync_files_multithreaded(config, dry_run=False):
    try:
        logger.info('inside Executing sync_files_multithreaded')
		#config, primary_server, secondaries, current_hostname = prepare_config_with_roles(config)
        include_paths = config.get('include_folders', [])
        logger.info(f'Include_folders - {include_paths}')
        folder_with_parsing = os.path.normpath(config.get("folder_with_parsing", ""))
        logger.info(f'folder_with_parsing - {folder_with_parsing}')
        start_time = datetime.now()
		#Uses `ThreadPoolExecutor` for parallelism.

        with concurrent.futures.ThreadPoolExecutor(max_workers=sync_max_workers) as executor:
            futures = []
            for folder in include_paths:
                logger.info(f' os.path.normpath(folder) = {os.path.normpath(folder)} and folder_with_parsing = {folder_with_parsing}')
                try:
                    if os.path.normpath(folder) == folder_with_parsing:
                        logger.info(f'sync_folder_with_parsing initiated for folder - {folder}')
                        futures.append(executor.submit(sync_folder_with_parsing, folder, config, dry_run))
                    else:
                        logger.info(f'sync_folder initiated for folder - {folder}')
                        futures.append(executor.submit(sync_folder, folder, config, dry_run))
                except Exception as folder_err:
                    logger.error(f"Error submitting sync task for folder {folder}: {str(folder_err)}")
                    raise folder_err

            concurrent.futures.wait(futures)

        end_time = datetime.now()
        logger.info(f"Total sync duration: {end_time - start_time}")
    except Exception as e:
        logger.error(f"Error in sync_files_multithreaded: {str(e)}")
        raise e

#Recursively lists all files and directories under a given path
def list_all_files_and_dirs(base_path):
    try:
        files = set()
        dirs = set()
        norm_base = os.path.normcase(os.path.normpath(os.path.realpath(base_path)))

        for root, subdirs, filenames in os.walk(base_path):
            norm_root = os.path.normcase(os.path.normpath(os.path.realpath(root)))

            for f in filenames:
                try:
                    rel_file = os.path.relpath(os.path.join(norm_root, f), norm_base)
                    files.add(rel_file)
                except Exception as file_err:
                    logger.error(f"Error processing file '{f}' in '{root}': {str(file_err)}")
                    raise file_err

            for d in subdirs:
                try:
                    rel_dir = os.path.relpath(os.path.join(norm_root, d), norm_base)
                    dirs.add(rel_dir)
                except Exception as dir_err:
                    logger.error(f"Error processing directory '{d}' in '{root}': {str(dir_err)}")
                    raise dir_err

        return files, dirs

    except Exception as e:
        logger.error(f"Error in list_all_files_and_dirs for {base_path}: {str(e)}")
        raise e
        #return set(), set()
    

#Compares primary and secondary folders - Archives files/folders missing in primary or extra in secondary
def compare_and_archive_for_secondary(primary_root, include_paths, target, config, dry_run=False):
    try:
        server_path = target['core_dir']
        archive_dir = target.get("archive_dir", os.path.join(server_path, "archived_old_files"))

        for primary_path in include_paths:
            try:
                rel_path = os.path.relpath(primary_path, primary_root)
                primary_files, primary_dirs = list_all_files_and_dirs(primary_path)
                secondary_path = os.path.join(server_path, rel_path)

                if not os.path.exists(secondary_path):
                    continue

                secondary_files, secondary_dirs = list_all_files_and_dirs(secondary_path)

                missing_files = primary_files - secondary_files
                logger.info(f'All missingFiles:\n{missing_files}')
                logger.info(f'**********secondary_files:\n{secondary_files} in \n {server_path}')
                logger.info(f'**********primary_files:\n{primary_files} in \n {primary_root}')
                
                extra_files = secondary_files - primary_files

                for file in missing_files:
                    full_path = os.path.join(secondary_path, file)
                    if os.path.exists(full_path):
                        archive_or_delete_file(full_path, f'Missing in {primary_path}', config, archive_dir, dry_run)
                logger.info(f'***********All extra_files:\n{extra_files}')
                for file in extra_files:
                    full_path = os.path.join(secondary_path, file)
                    if os.path.exists(full_path):
                        archive_or_delete_file(full_path, f'Extra not in {primary_path}', config, archive_dir, dry_run)
            except Exception as folder_err:
                logger.error(f"Error comparing folder {primary_path}: {str(folder_err)}")
                raise folder_err
    except Exception as e:
        logger.error(f"Error in compare_and_archive_for_secondary for {target['hostname']}: {str(e)}")
        raise e
    
        # Compare folders
        '''
        missing_dirs = primary_dirs - secondary_dirs
        for folder in missing_dirs:
            full_path = os.path.join(secondary_path, folder)
            if os.path.exists(full_path):
                archive_entire_folder(full_path, 'Folder missing in '+ primary_path, config, archive_dir, dry_run)
        '''
#Runs the comparison function for all secondary servers concurrently
def compare_and_archive_missing_files(config, dry_run=False):
    #config, primary_server, secondaries, current_hostname = prepare_config_with_roles(config)
    primary_root = os.path.normpath(os.path.abspath(primary_server["core_dir"]))
    include_paths = config.get('include_folders', [])
    
    with concurrent.futures.ThreadPoolExecutor(max_workers=compare_max_workers) as executor:
        logger.info(f'max_workers ={compare_max_workers}')
        futures = [
            executor.submit(compare_and_archive_for_secondary, primary_root, include_paths, target, config, dry_run)
            for target in secondaries
        ]
        
        concurrent.futures.wait(futures)

# Executes the sync and comparison functions
if __name__ == "__main__":
    #logger = setup_logging()
    #config = load_config()
    #include_paths = config.get("include_folders", [])
    #config, primary_server, secondaries, current_hostname = prepare_config_with_roles(config)
    #sync_max_workers = config.get("sync_max_workers", len(include_paths))
    #compare_max_workers = config.get("compare_max_workers", min(10, len(secondaries)))
    #config, primary_server, secondaries, current_hostname = prepare_config_with_roles(config)
    try:
        print(f'processes started @ {datetime.now().strftime("%Y-%m-%d_%H-%M-%S")}')
        logger.info('Starting sync and comparison operations')
        # Sync phase
        try:
            logger.info(f'Starting Executing sync_files_multithreaded')
            sync_files_multithreaded(config, dry_run=False)
            print(f'sync_files_multithreaded Completed @ {datetime.now().strftime("%Y-%m-%d_%H-%M-%S")}')
            logger.info(f'Done Executing sync_files_multithreaded')
        except Exception as sync_err:
            logger.error(f'Error during sync_files_multithreaded: {str(sync_err)}')
            print(f'Error in sync phase: {sync_err}')
            raise sync_err
			
        # Comparison phase
        try:
            logger.info('Starting Executing compare_and_archive_missing_files')
            compare_and_archive_missing_files(config)
            print(f'compare_and_archive_missing_files Completed @ {datetime.now().strftime("%Y-%m-%d_%H-%M-%S")}')
            logger.info(f'Done Executing compare_and_archive_missing_files')
        except Exception as compare_err:
            logger.error(f'Error during compare_and_archive_missing_files: {str(compare_err)}')
            print(f'Error in comparison phase: {compare_err}')
            raise compare_err
        
        print(f'Entire Processes Completed @ {datetime.now().strftime("%Y-%m-%d_%H-%M-%S")}')
        logger.info('All processes completed successfully')
	
    except Exception as main_err:
        logger.error(f'Main error in main execution block: {str(main_err)}')
        print(f'Main error occurred: {main_err}')
        raise main_err
    
