import logging
import time
import subprocess
import os

logger = logging.getLogger(__name__)

def print_job(job_id, file_info, supabase_client):
    """
    Downloads the file from Supabase Storage and sends it to the physical printer via CUPS
    """
    filename = file_info.get("filename")
    storage_path = file_info.get("storage_path")
    copies = file_info.get("copies", 1)
    sides = file_info.get("sides", "Single")
    color_mode = file_info.get("color_mode", "B&W")
    orientation = file_info.get("orientation", "Portrait")

    logger.info(f"============ PRINTING ============")
    logger.info(f"Job ID: {job_id}")
    logger.info(f"Filename: {filename}")
    logger.info(f"Settings: Copies={copies}, Sides={sides}, Color={color_mode}, Orientation={orientation}")
    
    # 1. Download the file from Supabase Storage
    logger.info(f"Downloading {storage_path} from Supabase...")
    
    try:
        signed_url = file_info.get("signed_url")
        if signed_url:
            logger.info("Signed URL found, downloading directly via requests...")
            import requests
            r = requests.get(signed_url)
            r.raise_for_status()
            response = r.content
        else:
            # Get the file data from the 'documents' bucket
            response = supabase_client.storage.from_('documents').download(storage_path)
        
        import tempfile
        import platform
        # Save locally
        local_filepath = os.path.join(tempfile.gettempdir(), filename)
        with open(local_filepath, "wb") as f:
            f.write(response)

        # Convert Office files (Word, Excel, PowerPoint) to PDF using ConvertAPI (or LibreOffice fallback)
        office_extensions = ('.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.odt', '.rtf', '.txt')
        if filename.lower().endswith(office_extensions):
            temp_dir = tempfile.gettempdir()
            convert_api_key = os.getenv("CONVERT_API_KEY") or os.getenv("CONVERTAPI_SECRET")
            converted_pdf_path = None

            # 1. Try ConvertAPI if API key is provided
            if convert_api_key:
                ext = os.path.splitext(filename)[1].lstrip('.').lower()
                logger.info(f"Office document detected ({filename}). Converting to PDF via ConvertAPI...")
                try:
                    try:
                        import convertapi
                        convertapi.api_secret = convert_api_key
                        result = convertapi.convert('pdf', {'File': local_filepath}, timeout=60)
                        saved_files = result.save_files(temp_dir)
                        if saved_files:
                            converted_pdf_path = saved_files[0]
                    except ImportError:
                        # Direct REST API call if convertapi module is not installed
                        logger.info("convertapi python module not installed; sending HTTP request to ConvertAPI endpoint...")
                        import requests
                        import base64
                        url = f"https://v2.convertapi.com/convert/{ext}/to/pdf?Secret={convert_api_key}"
                        with open(local_filepath, 'rb') as f:
                            r = requests.post(url, files={'File': (filename, f)})
                        r.raise_for_status()
                        data = r.json()
                        file_info = data['Files'][0]
                        pdf_bytes = base64.b64decode(file_info['FileData'])
                        converted_pdf_path = os.path.join(temp_dir, file_info['FileName'])
                        with open(converted_pdf_path, 'wb') as f_out:
                            f_out.write(pdf_bytes)

                    if converted_pdf_path and os.path.exists(converted_pdf_path):
                        local_filepath = converted_pdf_path
                        filename = os.path.basename(converted_pdf_path)
                        logger.info(f"Successfully converted to PDF via ConvertAPI: {local_filepath}")
                except Exception as e:
                    logger.error(f"ConvertAPI conversion failed: {str(e)}")

            # 2. Fallback to LibreOffice if ConvertAPI didn't produce a PDF and on Linux
            if not converted_pdf_path and platform.system() != "Windows":
                logger.info(f"Attempting LibreOffice conversion for {filename}...")
                try:
                    subprocess.run(
                        ["libreoffice", "--headless", "--convert-to", "pdf", "--outdir", temp_dir, local_filepath],
                        check=True,
                        capture_output=True
                    )
                    base_name = os.path.splitext(filename)[0]
                    pdf_filename = f"{base_name}.pdf"
                    pdf_filepath = os.path.join(temp_dir, pdf_filename)
                    if os.path.exists(pdf_filepath):
                        local_filepath = pdf_filepath
                        filename = pdf_filename
                        logger.info(f"Successfully converted to PDF via LibreOffice: {local_filepath}")
                    else:
                        logger.error("LibreOffice conversion completed but PDF file was not found!")
                except Exception as e:
                    logger.error(f"LibreOffice conversion failed: {str(e)}")
            elif not converted_pdf_path and platform.system() == "Windows":
                logger.warning("ConvertAPI was not used and LibreOffice conversion is only supported on Linux/Raspberry Pi. Windows will attempt default printing.")

            
        # Manually rotate image if landscape
        if orientation.lower() == "landscape" and filename.lower().endswith(('.jpg', '.jpeg', '.png')):
            try:
                from PIL import Image
                with Image.open(local_filepath) as img:
                    # Rotate 90 degrees and expand bounding box
                    img_rotated = img.rotate(90, expand=True)
                    img_rotated.save(local_filepath)
                logger.info("Successfully rotated image to Landscape using Pillow.")
                # Change orientation back to portrait for CUPS so it doesn't double-rotate
                orientation = "portrait"
            except ImportError:
                logger.warning("Pillow not installed! Could not physically rotate image. Please run 'pip install Pillow'")
            except Exception as e:
                logger.warning(f"Error rotating image: {e}")
                
        logger.info(f"File downloaded to {local_filepath}")
        
        # 2. Print depending on OS
        if platform.system() == "Windows":
            logger.info("Windows detected. Opening default print dialog...")
            os.startfile(local_filepath, "print")
            logger.info("Print command sent to Windows spooler!")
        else:
            printer_name = os.getenv("PRINTER_NAME", "test_printer")
            logger.info(f"Sending to CUPS printer: {printer_name}...")
            
            # Construct CUPS command with options
            lp_cmd = ["lp", "-d", printer_name]
            
            # We removed copies from lp_cmd because we will just loop the command
            copies_num = int(copies) if copies else 1
            
            # Sides (Duplex)
            if sides.lower() == "double":
                lp_cmd.extend(["-o", "sides=two-sided-long-edge"])
            else:
                lp_cmd.extend(["-o", "sides=one-sided"])
                
            # Color Mode
            if color_mode.lower() == "color":
                lp_cmd.extend(["-o", "print-color-mode=color"])
            else:
                lp_cmd.extend(["-o", "print-color-mode=monochrome"])

            # Orientation (will be portrait if we already rotated it manually)
            if orientation.lower() == "landscape":
                lp_cmd.extend(["-o", "landscape", "-o", "orientation-requested=4"])
            else:
                lp_cmd.extend(["-o", "portrait", "-o", "orientation-requested=3"])

            # Add fit-to-page so images actually rotate and fit properly
            lp_cmd.extend(["-o", "fit-to-page"])

            # Add the filepath at the end
            lp_cmd.append(local_filepath)

            # Run the lp command multiple times for copies
            for i in range(copies_num):
                logger.info(f"Sending copy {i+1} of {copies_num} to CUPS...")
                result = subprocess.run(
                    lp_cmd,
                    capture_output=True,
                    text=True
                )
                
                if result.returncode == 0:
                    logger.info(f"CUPS Output: {result.stdout.strip()}")
                else:
                    logger.error(f"CUPS Error: {result.stderr.strip()}")
            
            logger.info("All copies sent to printer queue successfully!")
            
    except Exception as e:
        logger.error(f"Failed to print job: {str(e)}")
        
    logger.info(f"==================================")
