from pathlib import Path
from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app import config
from app.auth import hash_password
from app.database import create_document, create_user, get_user_by_email, list_documents, update_document_status
from app.pdf_processor import process_and_index_document

IMAGES_DIR = Path(__file__).resolve().parent.parent / "static" / "images"


def _build_pdf(
    output_path: Path,
    title: str,
    subtitle: str,
    accent_hex: str,
    image_filename: str,
    pages: list[dict],
) -> None:
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=title,
    )
    styles = getSampleStyleSheet()
    banner_title_style = ParagraphStyle(
        "BannerTitle",
        parent=styles["Heading1"],
        fontSize=18,
        leading=22,
        textColor=colors.white,
        spaceAfter=3,
    )
    banner_sub_style = ParagraphStyle(
        "BannerSub",
        parent=styles["Normal"],
        fontSize=10,
        leading=13,
        textColor=colors.HexColor("#E0F2FE"),
        spaceAfter=0,
    )
    h2_style = ParagraphStyle(
        "SectionHead",
        parent=styles["Heading2"],
        fontSize=12.5,
        textColor=colors.HexColor("#002C5F"),
        spaceBefore=8,
        spaceAfter=4,
    )
    body_style = ParagraphStyle(
        "BodyLine",
        parent=styles["Normal"],
        fontSize=9.6,
        leading=13.5,
        spaceAfter=3,
    )

    banner_tbl = Table(
        [[Paragraph(title, banner_title_style)], [Paragraph(subtitle, banner_sub_style)]],
        colWidths=[178 * mm],
    )
    banner_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#002C5F")),
                ("LINEBELOW", (0, -1), (-1, -1), 3, colors.HexColor(accent_hex)),
                ("TOPPADDING", (0, 0), (-1, 0), 10),
                ("BOTTOMPADDING", (0, -1), (-1, -1), 10),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
            ]
        )
    )

    story = [banner_tbl, Spacer(1, 8)]

    img_path = IMAGES_DIR / image_filename
    if img_path.exists():
        with PILImage.open(img_path) as im:
            w, h = im.size
        target_w = 152 * mm
        target_h = target_w * (h / max(w, 1))
        if target_h > 92 * mm:
            target_h = 92 * mm
            target_w = target_h * (w / max(h, 1))
        car_img = Image(str(img_path), width=target_w, height=target_h)
        car_img.hAlign = "CENTER"
        story.append(car_img)
        story.append(Spacer(1, 8))

    for page_idx, page in enumerate(pages):
        if page_idx > 0:
            story.append(PageBreak())
        for section in page["sections"]:
            story.append(Paragraph(section["heading"], h2_style))
            for item in section.get("lines", []):
                story.append(Paragraph(item, body_style))
            if "table" in section:
                tbl = Table(section["table"], repeatRows=1)
                tbl.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#002C5F")),
                            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                            ("FONTSIZE", (0, 0), (-1, -1), 8.2),
                            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F0F9FF")]),
                            ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("PADDING", (0, 0), (-1, -1), 5),
                        ]
                    )
                )
                story.append(Spacer(1, 6))
                story.append(tbl)
            story.append(Spacer(1, 5))

    doc.build(story)


BROCHURE_SPECS = [
    {
        "filename": "Hyundai_Alcazar_Brochure.pdf",
        "model": "Alcazar",
        "accent": "#00AAD2",
        "image": "alcazar.jpg",
        "title": "Hyundai ALCAZAR — Official Product Brochure (India)",
        "subtitle": "6 & 7 Seater Premium SUV | 1.5L Turbo GDi Petrol & 1.5L U2 CRDi Diesel",
        "pages": [
            {
                "sections": [
                    {
                        "heading": "Vehicle Overview & Dimensions",
                        "lines": [
                            "Model: Hyundai Alcazar",
                            "Body Style: 6-Seater (Captain Seats) & 7-Seater (Bench) Three-Row SUV",
                            "Length: 4,560 mm | Width: 1,800 mm | Height: 1,710 mm",
                            "Wheelbase: 2,760 mm | Fuel Tank Capacity: 50 Litres",
                            "Seating Configurations: 6-seater with 2nd-row captain seats and 7-seater with 60:40 split 2nd-row bench and 50:50 split 3rd-row seats.",
                        ],
                    },
                    {
                        "heading": "Engine & Transmission Specifications",
                        "lines": [
                            "Engine Option 1: 1.5L Turbo GDi Petrol Engine",
                            "Power / Torque: 160 PS @ 5,500 rpm / 253 Nm @ 1,500 - 3,500 rpm",
                            "Transmissions: 6-Speed Manual (6MT) or 7-Speed Dual Clutch Transmission (7DCT) with paddle shifters",
                            "Engine Option 2: 1.5L U2 CRDi Diesel Engine",
                            "Power / Torque: 116 PS @ 4,000 rpm / 250 Nm @ 1,500 - 2,750 rpm",
                            "Transmissions: 6-Speed Manual (6MT) or 6-Speed Automatic (6AT)",
                            "Drive Modes & Traction Control: Eco, Normal, Sport drive modes; Snow, Mud, Sand traction control modes (on automatic variants).",
                        ],
                    },
                ]
            },
            {
                "sections": [
                    {
                        "heading": "Standard Safety & Hyundai SmartSense Level 2 ADAS",
                        "lines": [
                            "Standard Safety: 6 Airbags (Driver, Passenger, Side & Curtain), ABS with EBD, Electronic Stability Control (ESC), Vehicle Stability Management (VSM), Hill-start Assist Control (HAC), All-Wheel Disc Brakes, Highline TPMS, Rear Parking Sensors, Rear Camera with dynamic guidelines, ISOFIX child seat anchors, Emergency Stop Signal (ESS), 3-point seatbelts for all seats.",
                            "Hill Descent Control (HDC) and Surround View Monitor (360-degree camera) on higher trims.",
                            "Hyundai SmartSense Level 2 ADAS (Platinum & Signature): Forward Collision-Avoidance Assist (FCA) for Car, Pedestrian, Cycle & Junction Turning; Smart Cruise Control with Stop & Go; Lane Keeping Assist (LKA); Lane Following Assist (LFA); Blind-Spot View Monitor (BVM) & Blind-Spot Collision-Avoidance Assist (BCA); Rear Cross-Traffic Collision-Avoidance Assist (RCCA); High Beam Assist (HBA); Driver Attention Warning (DAW).",
                        ],
                    },
                    {
                        "heading": "Comfort, Luxury & Technology Features",
                        "lines": [
                            "Infotainment & Cluster: Dual 10.25-inch integrated HD infotainment touchscreen and digital instrument cluster.",
                            "Connectivity: Hyundai Bluelink connected car technology with over-the-air updates, NFC Digital Key, Android Auto & Apple CarPlay.",
                            "Audio: Bose 8-speaker premium sound system (Signature trim).",
                            "Comfort & Seating: Voice-enabled Smart Panoramic Sunroof, Dual-Zone Automatic Climate Control (DATC), 1st & 2nd row ventilated seats (6-seater Signature/Platinum), 8-way power driver & passenger seats with memory function, 2nd-row captain seat thigh cushion extension & wing-type headrests, wireless smartphone chargers (front & 2nd row), acoustic windshield.",
                        ],
                    },
                ]
            },
            {
                "sections": [
                    {
                        "heading": "Alcazar Variant Comparison (Executive, Prestige, Platinum, Signature)",
                        "lines": [
                            "The Hyundai Alcazar is offered across four core trim levels: Executive, Prestige, Platinum, and Signature (plus Signature Knight).",
                        ],
                        "table": [
                            ["Feature / Spec", "Executive (Base)", "Prestige", "Platinum", "Signature (Top)"],
                            ["Powertrains", "1.5L Turbo Petrol 6MT / 1.5L Diesel 6MT", "1.5L Turbo Petrol 6MT / 1.5L Diesel 6MT", "1.5L Turbo Petrol 7DCT / 1.5L Diesel 6MT", "1.5L Turbo Petrol 7DCT / 1.5L Diesel 6AT"],
                            ["Seating Options", "7-Seater", "7-Seater", "6-Seater & 7-Seater", "6-Seater & 7-Seater"],
                            ["Safety", "6 Airbags, ESC, VSM, HAC, All-Disc Brakes, TPMS", "All Executive + Rear Camera, Auto Headlamps", "Adds Level 2 ADAS, 360 Camera, Blind-Spot Monitor", "Full Level 2 ADAS + Front Parking Sensors + Rain Sensing Wipers"],
                            ["Infotainment & Tech", "Manual AC, Digital Cluster, Rear AC Vents", "10.25-inch Touchscreen, Bluelink, Dual-Zone AC", "Dual 10.25-inch Screens, Bose 8-Speaker Audio, Digital Key", "Dual 10.25-inch Screens, Bose Audio, 2nd Row Wireless Charger"],
                            ["Comfort & Exterior", "17-inch Alloy Wheels, Quad-Beam LED Headlamps", "Panoramic Sunroof (Petrol), Wireless Charger, Cruise Control", "Panoramic Sunroof, 18-inch Alloys, 8-Way Power Driver Seat", "Ventilated 1st & 2nd Row Seats (6S), Memory Driver Seat, Power Boss Mode"],
                        ],
                    }
                ]
            },
        ],
    },
    {
        "filename": "Hyundai_Creta_Brochure.pdf",
        "model": "Creta",
        "accent": "#E11D48",
        "image": "creta.jpg",
        "title": "Hyundai CRETA — Official Product Brochure (India)",
        "subtitle": "5-Seater Midsize SUV | 1.5L MPi Petrol, 1.5L Turbo GDi Petrol & 1.5L U2 CRDi Diesel",
        "pages": [
            {
                "sections": [
                    {
                        "heading": "Vehicle Overview & Dimensions",
                        "lines": [
                            "Model: Hyundai Creta",
                            "Body Style: 5-Seater Midsize SUV",
                            "Length: 4,330 mm | Width: 1,790 mm | Height: 1,635 mm | Wheelbase: 2,610 mm",
                            "Boot Space: 433 Litres | Fuel Tank Capacity: 50 Litres",
                            "Seating Configuration: 5-seater with 60:40 split rear seatback and 2-step rear recline.",
                        ],
                    },
                    {
                        "heading": "Engine & Transmission Specifications",
                        "lines": [
                            "Engine Option 1: 1.5L MPi Naturally Aspirated Petrol Engine",
                            "Power / Torque: 115 PS @ 6,300 rpm / 143.8 Nm @ 4,500 rpm",
                            "Transmissions: 6-Speed Manual (6MT) or Intelligent Variable Transmission (IVT)",
                            "Engine Option 2: 1.5L Kappa Turbo GDi Petrol Engine",
                            "Power / Torque: 160 PS @ 5,500 rpm / 253 Nm @ 1,500 - 3,500 rpm",
                            "Transmission: 7-Speed Dual Clutch Transmission (7DCT)",
                            "Engine Option 3: 1.5L U2 CRDi Diesel Engine",
                            "Power / Torque: 116 PS @ 4,000 rpm / 250 Nm @ 1,500 - 2,750 rpm",
                            "Transmissions: 6-Speed Manual (6MT) or 6-Speed Automatic (6AT)",
                        ],
                    },
                ]
            },
            {
                "sections": [
                    {
                        "heading": "Safety & Level 2 ADAS Features",
                        "lines": [
                            "Standard Safety (36 Standard Features across all variants): 6 Airbags (Driver, Passenger, Side & Curtain), Electronic Stability Control (ESC), Vehicle Stability Management (VSM), Hill-start Assist Control (HAC), All-Wheel Disc Brakes, Highline TPMS, ABS with EBD, 3-point seatbelts for all seats, ISOFIX anchors, Rear Parking Sensors, Emergency Stop Signal.",
                            "Hyundai SmartSense Level 2 ADAS (SX(O) and select trims — 19 features): Forward Collision-Avoidance Assist (FCA), Blind-Spot Collision-Avoidance Assist (BCA), Blind-Spot View Monitor (BVM), Surround View Monitor (SVM), Lane Keeping Assist (LKA), Lane Following Assist (LFA), Smart Cruise Control with Stop & Go, Rear Cross-Traffic Collision-Avoidance Assist (RCCA), High Beam Assist (HBA), Safe Exit Warning, Driver Attention Warning.",
                        ],
                    },
                    {
                        "heading": "Comfort, Technology & Variant Lineup (E, EX, S, SX, SX(O))",
                        "lines": [
                            "E (Base): 1.5L MPi Petrol 6MT / Diesel 6MT, 6 Airbags, ESC, All-Disc Brakes, 60:40 split rear seat, rear AC vents, 16-inch steel wheels.",
                            "EX: Adds 8-inch touchscreen with wireless Android Auto & Apple CarPlay, steering-mounted controls, power-adjustable ORVMs, shark-fin antenna.",
                            "S / S(O): Adds LED DRLs, auto headlamps, cruise control, rear camera, cooled glovebox, rear sunshades, Panoramic Sunroof & Dual-Zone AC on S(O).",
                            "SX / SX Tech: Adds 17-inch diamond-cut alloys, Quad-beam LED headlamps, Horizon LED DRL, Voice-enabled Panoramic Sunroof, Dual 10.25-inch displays, wireless charger, paddle shifters (AT).",
                            "SX(O) (Top): Adds 8-way power driver seat, ventilated front seats, Bose 8-speaker premium sound system, 360-degree camera, Electronic Parking Brake with Auto Hold, and Level 2 ADAS.",
                        ],
                    },
                ]
            },
        ],
    },
    {
        "filename": "Hyundai_i20_Brochure.pdf",
        "model": "i20",
        "accent": "#2563EB",
        "image": "i20.jpg",
        "title": "Hyundai i20 — Official Product Brochure (India)",
        "subtitle": "5-Door Premium Hatchback | 1.2L Kappa Petrol Engine",
        "pages": [
            {
                "sections": [
                    {
                        "heading": "Vehicle Overview, Dimensions & Performance",
                        "lines": [
                            "Model: Hyundai i20",
                            "Body Style: 5-Door Premium Hatchback",
                            "Length: 3,995 mm | Width: 1,775 mm | Height: 1,505 mm | Wheelbase: 2,580 mm",
                            "Boot Space: 311 Litres | Fuel Tank Capacity: 37 Litres",
                            "Engine: 1.2L Kappa 4-Cylinder Petrol Engine (1,197 cc)",
                            "Max Power: 83 PS @ 6,000 rpm (5-Speed Manual) / 88 PS @ 6,000 rpm (IVT Automatic)",
                            "Max Torque: 114.7 Nm @ 4,200 rpm",
                            "Transmissions: 5-Speed Manual (5MT) or Intelligent Variable Transmission (IVT)",
                            "Claimed ARAI Mileage: 16 to 20 kmpl depending on transmission and driving conditions.",
                        ],
                    },
                    {
                        "heading": "Safety, Comfort & Technology Features",
                        "lines": [
                            "Standard Safety: 6 Airbags (Driver, Passenger, Side & Curtain), Electronic Stability Control (ESC), Vehicle Stability Management (VSM), Hill-start Assist Control (HAC), ABS with EBD, Highline TPMS, 3-point seatbelts with reminders for all seats, ISOFIX child seat anchors, Emergency Stop Signal (ESS), Rear parking sensors and rear camera with dynamic guidelines.",
                            "Comfort & Technology: Electric Sunroof, 10.25-inch HD Touchscreen Infotainment (on top trims) with Apple CarPlay & Android Auto, Bose 7-speaker premium audio (Asta(O)), Hyundai Bluelink connected car technology (60+ features), Wireless phone charger with cooling pad, Ambient lighting, Automatic climate control, Rear AC vents, Type-C USB fast charger, R16 Diamond-cut alloy wheels, LED headlamps with signature LED DRLs and Z-shaped LED tail lamps.",
                            "Ideal Customer Profile: Urban professionals and small families wanting sporty hatchback styling, wide cabin stance (1,775 mm), smooth IVT automatic gearbox, sunroof, and advanced ESC/VSM stability safety.",
                        ],
                    },
                ]
            }
        ],
    },
    {
        "filename": "Hyundai_Aura_Brochure.pdf",
        "model": "Aura",
        "accent": "#0D9488",
        "image": "aura.jpg",
        "title": "Hyundai AURA — Official Product Brochure (India)",
        "subtitle": "Compact Sedan | 1.2L Kappa Petrol & Factory-Fitted Bi-Fuel CNG",
        "pages": [
            {
                "sections": [
                    {
                        "heading": "Vehicle Overview, Dimensions & Performance",
                        "lines": [
                            "Model: Hyundai Aura",
                            "Body Style: 4-Door Compact Sedan",
                            "Length: 3,995 mm | Width: 1,680 mm | Height: 1,520 mm | Wheelbase: 2,450 mm",
                            "Boot Space: 402 Litres (Petrol) | Fuel Tank Capacity: 37 Litres (Petrol) / 65L water-equivalent CNG cylinder",
                            "Engine Option 1: 1.2L Kappa 4-Cylinder Petrol Engine (1,197 cc)",
                            "Max Power / Torque (Petrol): 83 PS @ 6,000 rpm / 113.8 Nm @ 4,000 rpm",
                            "Engine Option 2: 1.2L Bi-Fuel (Petrol + CNG) Engine",
                            "Max Power / Torque (CNG): 69 PS @ 6,000 rpm / 95.2 Nm @ 4,000 rpm",
                            "Transmissions: 5-Speed Manual (5MT) or 5-Speed Smart Auto AMT (Petrol); 5-Speed Manual (CNG)",
                            "Claimed Mileage: ~20-21 kmpl (Petrol) and ~22 km/kg (CNG).",
                        ],
                    },
                    {
                        "heading": "Safety, Comfort & Technology Features",
                        "lines": [
                            "Standard Safety: 6 Airbags (Driver, Passenger, Side & Curtain) across all trims, ABS with EBD, 3-point seatbelts with reminders for all occupants, Electronic Stability Control (ESC) & Hill-start Assist Control (HAC) on higher/AMT trims, Tyre Pressure Monitoring System (TPMS Highline), ISOFIX anchors, Rear parking sensors & camera, Emergency Stop Signal, Burglar alarm & engine immobilizer.",
                            "Comfort & Technology: 8-inch Touchscreen Display Audio with Apple CarPlay & Android Auto, Automatic headlamps, Cruise control, Wireless phone charger, Type-C fast USB charger, Rear AC vents, Cooled glovebox, Footwell lighting, Rear center armrest with cupholders, R15 Diamond-cut alloy wheels, LED Daytime Running Lights (DRLs) and projector headlamps.",
                            "Ideal Customer Profile: Value-conscious families, frequent highway travelers needing large 402 L boot space for luggage, and high-mileage city commuters seeking a factory-fitted Bi-Fuel CNG sedan or budget-friendly AMT automatic.",
                        ],
                    },
                ]
            }
        ],
    },
]


def ensure_seed_data() -> None:
    if not config.SEED_DEMO_DATA:
        return

    demo_user = get_user_by_email(config.DEMO_EMAIL)
    if not demo_user:
        demo_user = create_user(
            full_name="Hyundai Demo Consultant",
            email=config.DEMO_EMAIL,
            password_hash=hash_password(config.DEMO_PASSWORD),
        )

    existing_docs = list_documents()
    existing_by_name = {d["original_name"]: d for d in existing_docs}

    if not existing_docs:
        for spec in BROCHURE_SPECS:
            file_path = config.UPLOADS_DIR / spec["filename"]
            _build_pdf(
                output_path=file_path,
                title=spec["title"],
                subtitle=spec["subtitle"],
                accent_hex=spec["accent"],
                image_filename=spec["image"],
                pages=spec["pages"],
            )
            doc_record = create_document(
                user_id=demo_user["id"],
                filename=spec["filename"],
                original_name=spec["filename"],
                vehicle_model=spec["model"],
                file_size=file_path.stat().st_size,
                file_path=str(file_path),
            )
            process_and_index_document(
                document_id=doc_record["id"],
                file_path=file_path,
                document_name=spec["filename"],
                vehicle_model=spec["model"],
            )
        return

    # Upgrade legacy text-only seed PDFs if present without embedded car images
    for spec in BROCHURE_SPECS:
        existing = existing_by_name.get(spec["filename"])
        if existing and existing.get("file_size", 0) < 35000:
            target_path = Path(existing["file_path"])
            target_path.parent.mkdir(parents=True, exist_ok=True)
            _build_pdf(
                output_path=target_path,
                title=spec["title"],
                subtitle=spec["subtitle"],
                accent_hex=spec["accent"],
                image_filename=spec["image"],
                pages=spec["pages"],
            )
            process_and_index_document(
                document_id=existing["id"],
                file_path=target_path,
                document_name=spec["filename"],
                vehicle_model=spec["model"],
            )
            update_document_status(
                existing["id"], "indexed", file_size=target_path.stat().st_size
            )
