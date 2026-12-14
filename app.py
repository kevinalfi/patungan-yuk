import re
import urllib.parse
import uuid
from typing import Any, Dict, List

import pytesseract
import streamlit as st
from PIL import Image, ImageEnhance, ImageOps

# ==========================================
# KONFIGURASI HALAMAN
# ==========================================
st.set_page_config(
    page_title="PatunganYuk - Split Bill & OCR Lokal",
    page_icon="🧾",
    layout="wide",
)

# ==========================================
# FUNGSI PREPROCESSING & PARSER OCR LOKAL
# ==========================================
def preprocess_receipt_image(image: Image.Image) -> Image.Image:
    """Tingkatkan kontras & ketajaman gambar struk sebelum dibaca Tesseract."""
    img = ImageOps.exif_transpose(image)
    img = ImageOps.grayscale(img)

    # Perbesar gambar jika resolusi terlalu kecil agar angka terbaca jelas
    min_width = 1200
    if img.width < min_width:
        scale = min_width / img.width
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.Resampling.LANCZOS)

    img = ImageOps.autocontrast(img, cutoff=1)
    img = ImageEnhance.Sharpness(img).enhance(1.5)
    return img


def run_tesseract_ocr(image: Image.Image) -> str:
    """Jalankan Tesseract OCR (prioritas bahasa Indonesia + Inggris)."""
    processed = preprocess_receipt_image(image)
    config = "--oem 3 --psm 6"
    try:
        return pytesseract.image_to_string(processed, lang="ind+eng", config=config)
    except pytesseract.TesseractError:
        # Fallback jika paket bahasa Indonesia tidak terpasang di komputer lokal
        return pytesseract.image_to_string(processed, lang="eng", config=config)


def clean_price(raw_str: str) -> float:
    """Ubah string harga Rupiah (mis. '45.000', '45,000.00', 'Rp 15.000') menjadi float."""
    s = raw_str.strip()
    # Hapus sen di akhir seperti ,00 atau .00
    s = re.sub(r"[.,]00$", "", s)
    digits = re.sub(r"\D", "", s)
    return float(digits) if digits else 0.0


def parse_receipt_text(raw_text: str) -> Dict[str, Any]:
    """Ekstrak nama toko, daftar menu, pajak, service, dan diskon dari teks mentah OCR."""
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]

    store_name = "Struk Belanja"
    items: List[Dict[str, Any]] = []
    tax = 0.0
    service = 0.0
    discount = 0.0

    # Pola harga di akhir baris: mendukung pemisah ribuan (45.000 / 45,000) atau minimal 4 digit (15000)
    price_end_pattern = re.compile(
        r"(?:rp\.?\s*)?(\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{2})?|\d{4,7})\s*$",
        re.IGNORECASE,
    )

    ignore_keywords = (
        "subtotal", "sub total", "sub-total", "grand total", "total bayar",
        "total belanja", "total tagihan", "total", "tunai", "cash",
        "kembalian", "kembali", "change", "qris", "debit", "kredit",
        "credit", "card", "transfer", "gopay", "ovo", "dana", "shopeepay",
        "bca", "mandiri", "bni", "bri", "terima kasih", "thank you",
    )

    # Tebak nama toko dari baris pertama yang mengandung huruf
    for line in lines[:5]:
        if re.search(r"[A-Za-z]{3,}", line) and not any(k in line.lower() for k in ("struk", "nota", "receipt", "welcome", "jl.", "telp")):
            store_name = re.sub(r"[^A-Za-z0-9\s&'.-]", "", line).strip()
            break

    for line in lines:
        low = line.lower()
        price_match = price_end_pattern.search(line)
        if not price_match:
            continue

        amount = clean_price(price_match.group(1))
        if amount <= 0:
            continue

        left_part = line[: price_match.start()].strip(" -.:|")

        # 1. Cek Pajak (PB1 / PPN / Tax)
        if any(k in low for k in ("pb1", "pb 1", "ppn", "tax", "pajak", "vat")):
            tax += amount
            continue

        # 2. Cek Service Charge
        if any(k in low for k in ("service", "servis", "svc", "biaya layanan")):
            service += amount
            continue

        # 3. Cek Diskon / Promo
        if any(k in low for k in ("diskon", "discount", "disc", "potongan", "promo", "voucher")):
            discount += amount
            continue

        # 4. Abaikan baris ringkasan / pembayaran
        if any(k in low for k in ignore_keywords):
            continue

        # 5. Ekstrak nama menu dan qty
        qty = 1
        unit_price = amount
        name = left_part

        # Pola A: "Es Kopi Susu 3 x 22.000" atau "Es Kopi Susu 3 @ 22.000"
        m_inline = re.match(
            r"^(.+?)\s+(\d{1,2})\s*[@xX*]\s*(?:rp\.?\s*)?(\d{1,3}(?:[.,]\d{3})+|\d{4,7})$",
            left_part,
        )
        # Pola B: "3x Es Kopi Susu" atau "3 Es Kopi Susu" di awal baris
        m_lead = re.match(r"^(\d{1,2})\s*[xX*]?\s+([A-Za-z].+)$", left_part)
        # Pola C: "Nasi Goreng Spesial   2" (qty di kolom sebelum harga total)
        m_trail = re.match(r"^([A-Za-z].+?)\s+(\d{1,2})$", left_part)

        if m_inline:
            name = m_inline.group(1).strip()
            qty = max(1, int(m_inline.group(2)))
            parsed_unit = clean_price(m_inline.group(3))
            unit_price = parsed_unit if parsed_unit > 0 else (amount / qty)
        elif m_lead:
            qty = max(1, int(m_lead.group(1)))
            name = m_lead.group(2).strip()
            unit_price = amount / qty
        elif m_trail:
            name = m_trail.group(1).strip()
            qty = max(1, int(m_trail.group(2)))
            unit_price = amount / qty

        # Bersihkan karakter sampah di awal/akhir nama item
        name = re.sub(r"^[^A-Za-z0-9]+|[^A-Za-z0-9)]+$", "", name).strip()
        if len(name) >= 2 and re.search(r"[A-Za-z]", name):
            items.append(
                {
                    "id": str(uuid.uuid4()),
                    "name": name,
                    "qty": qty,
                    "unit_price": round(unit_price, 2),
                    "assigned_to": [],
                }
            )

    return {
        "store_name": store_name or "Struk Belanja",
        "items": items,
        "tax": tax,
        "service": service,
        "discount": discount,
    }


def format_rp(amount: float) -> str:
    return f"Rp {int(round(amount)):,}".replace(",", ".")


def load_demo_data():
    st.session_state.store_name = "Kopi Kenangan & Bistro Jakarta"
    st.session_state.participants = ["Budi", "Siti", "Andi"]
    st.session_state.items = [
        {"id": str(uuid.uuid4()), "name": "Nasi Goreng Spesial", "qty": 1, "unit_price": 45000.0, "assigned_to": ["Budi"]},
        {"id": str(uuid.uuid4()), "name": "Ayam Bakar Madu", "qty": 1, "unit_price": 52000.0, "assigned_to": ["Siti"]},
        {"id": str(uuid.uuid4()), "name": "Spaghetti Carbonara", "qty": 1, "unit_price": 58000.0, "assigned_to": ["Andi"]},
        {"id": str(uuid.uuid4()), "name": "Es Kopi Susu", "qty": 3, "unit_price": 22000.0, "assigned_to": ["Budi", "Siti", "Andi"]},
        {"id": str(uuid.uuid4()), "name": "French Fries Sharing", "qty": 1, "unit_price": 35000.0, "assigned_to": ["Budi", "Siti", "Andi"]},
    ]
    st.session_state.tax = 25600.0
    st.session_state.service = 12800.0
    st.session_state.discount = 15000.0
    st.session_state.paid_status = {"Budi": True, "Siti": False, "Andi": False}
    st.session_state.raw_ocr_text = ""


# ==========================================
# INISIALISASI SESSION STATE
# ==========================================
if "store_name" not in st.session_state:
    st.session_state.store_name = "Makan Bareng"
if "participants" not in st.session_state:
    st.session_state.participants = ["Budi", "Siti"]
if "items" not in st.session_state:
    st.session_state.items = []
if "tax" not in st.session_state:
    st.session_state.tax = 0.0
if "service" not in st.session_state:
    st.session_state.service = 0.0
if "discount" not in st.session_state:
    st.session_state.discount = 0.0
if "paid_status" not in st.session_state:
    st.session_state.paid_status = {}
if "payment_info" not in st.session_state:
    st.session_state.payment_info = ""
if "raw_ocr_text" not in st.session_state:
    st.session_state.raw_ocr_text = ""


# ==========================================
# SIDEBAR: SCAN STRUK LOKAL & PESERTA
# ==========================================
with st.sidebar:
    st.title("🧾 PatunganYuk")
    st.caption("Split Bill & OCR Lokal (100% Gratis Tanpa API)")

    st.divider()

    st.subheader("1. Pindai Struk (Tesseract OCR)")
    uploaded_file = st.file_uploader("Upload foto struk (JPG/PNG)", type=["jpg", "jpeg", "png"])

    if uploaded_file is not None:
        img = Image.open(uploaded_file)
        st.image(img, caption="Pratinjau Struk", use_container_width=True)
        if st.button("🔍 Scan Struk Sekarang", type="primary", use_container_width=True):
            with st.spinner("Membaca teks struk dengan Tesseract OCR..."):
                try:
                    raw_text = run_tesseract_ocr(img)
                    st.session_state.raw_ocr_text = raw_text
                    parsed = parse_receipt_text(raw_text)

                    st.session_state.store_name = parsed["store_name"]
                    st.session_state.items = parsed["items"]
                    st.session_state.tax = parsed["tax"]
                    st.session_state.service = parsed["service"]
                    st.session_state.discount = parsed["discount"]

                    if parsed["items"]:
                        st.success(f"Berhasil mengekstrak {len(parsed['items'])} item!")
                    else:
                        st.warning("Teks terbaca, tetapi pola item tidak terdeteksi otomatis. Cek 'Teks Mentah OCR' atau tambah manual.")
                    st.rerun()
                except Exception as e:
                    st.error(f"Gagal menjalankan Tesseract OCR: {e}")

    if st.button("✨ Gunakan Struk Contoh (Demo)", use_container_width=True):
        load_demo_data()
        st.rerun()

    if st.session_state.raw_ocr_text:
        with st.expander("📄 Lihat Teks Mentah Hasil OCR"):
            st.text(st.session_state.raw_ocr_text)

    st.divider()

    # Manajemen Peserta
    st.subheader("2. Daftar Peserta")
    with st.form("add_participant_form", clear_on_submit=True):
        new_person = st.text_input("Tambah nama peserta", placeholder="Contoh: Rina")
        submitted_person = st.form_submit_button("Tambah Peserta", use_container_width=True)
        if submitted_person and new_person.strip():
            name_clean = new_person.strip()
            if name_clean not in st.session_state.participants:
                st.session_state.participants.append(name_clean)
                st.session_state.paid_status[name_clean] = False
                st.rerun()
            else:
                st.warning("Nama sudah ada di daftar.")

    for person in list(st.session_state.participants):
        col_p1, col_p2 = st.columns([4, 1])
        col_p1.write(f"👤 **{person}**")
        if col_p2.button("✖", key=f"del_person_{person}", help=f"Hapus {person}"):
            st.session_state.participants.remove(person)
            st.session_state.paid_status.pop(person, None)
            for item in st.session_state.items:
                if person in item["assigned_to"]:
                    item["assigned_to"].remove(person)
            st.rerun()

    st.divider()
    st.subheader("3. Info Rekening / QRIS")
    st.session_state.payment_info = st.text_area(
        "Rekening / E-Wallet penerima transfer (opsional)",
        value=st.session_state.payment_info,
        placeholder="BCA 1234567890 a.n. Budi\nGoPay/OVO: 0812xxxx",
        height=85,
    )


# ==========================================
# HALAMAN UTAMA
# ==========================================
st.title("🧾 PatunganYuk — Split Bill Otomatis")
st.session_state.store_name = st.text_input("Nama Tempat / Acara", value=st.session_state.store_name)

tab_items, tab_summary = st.tabs(["📝 Daftar Item & Pembagian", "💰 Ringkasan & Tagihan WhatsApp"])

# ------------------------------------------
# TAB 1: DAFTAR ITEM & PEMBAGIAN
# ------------------------------------------
with tab_items:
    with st.expander("➕ Tambah Item Manual", expanded=(len(st.session_state.items) == 0)):
        with st.form("add_item_form", clear_on_submit=True):
            c1, c2, c3 = st.columns([3, 1, 2])
            i_name = c1.text_input("Nama Menu/Item", placeholder="Es Teh Manis")
            i_qty = c2.number_input("Qty", min_value=1, value=1, step=1)
            i_price = c3.number_input("Harga Satuan (Rp)", min_value=0.0, value=15000.0, step=1000.0)
            i_assigned = st.multiselect("Dibagi ke siapa?", options=st.session_state.participants)
            if st.form_submit_button("Simpan Item", type="primary"):
                if i_name.strip():
                    st.session_state.items.append(
                        {
                            "id": str(uuid.uuid4()),
                            "name": i_name.strip(),
                            "qty": int(i_qty),
                            "unit_price": float(i_price),
                            "assigned_to": i_assigned,
                        }
                    )
                    st.rerun()
                else:
                    st.warning("Nama item tidak boleh kosong.")

    if not st.session_state.items:
        st.info("Belum ada item. Upload foto struk di sidebar, tambah manual, atau klik **Gunakan Struk Contoh (Demo)**.")
    else:
        col_btn1, col_btn2 = st.columns([1, 4])
        if col_btn1.button("👥 Bagi Rata Semua Item"):
            for item in st.session_state.items:
                item["assigned_to"] = list(st.session_state.participants)
            st.rerun()

        st.markdown("---")
        for idx, item in enumerate(st.session_state.items):
            item_id = item["id"]
            with st.container(border=True):
                r1, r2, r3, r4, r5 = st.columns([3, 1, 2, 3.5, 0.7])
                item["name"] = r1.text_input("Item", value=item["name"], key=f"name_{item_id}", label_visibility="collapsed")
                item["qty"] = r2.number_input("Qty", min_value=1, value=int(item["qty"]), step=1, key=f"qty_{item_id}", label_visibility="collapsed")
                item["unit_price"] = r3.number_input(
                    "Harga Satuan",
                    min_value=0.0,
                    value=float(item["unit_price"]),
                    step=500.0,
                    key=f"price_{item_id}",
                    label_visibility="collapsed",
                )

                valid_assigned = [p for p in item["assigned_to"] if p in st.session_state.participants]
                item["assigned_to"] = r4.multiselect(
                    "Peserta",
                    options=st.session_state.participants,
                    default=valid_assigned,
                    key=f"assign_{item_id}",
                    placeholder="Pilih peserta...",
                    label_visibility="collapsed",
                )

                if r5.button("🗑️", key=f"del_item_{item_id}", help="Hapus item"):
                    st.session_state.items.pop(idx)
                    st.rerun()

                line_total = item["qty"] * item["unit_price"]
                if item["assigned_to"]:
                    per_person = line_total / len(item["assigned_to"])
                    st.caption(f"Subtotal: **{format_rp(line_total)}** • {format_rp(per_person)} / orang")
                else:
                    st.caption(f"Subtotal: **{format_rp(line_total)}** • ⚠️ *Belum dipilih pesertanya*")

    st.markdown("### Biaya Tambahan & Diskon")
    c_tax, c_srv, c_disc, c_mode = st.columns([2, 2, 2, 2.5])
    st.session_state.tax = c_tax.number_input("Pajak / PB1 / PPN (Rp)", min_value=0.0, value=float(st.session_state.tax), step=1000.0)
    st.session_state.service = c_srv.number_input("Service Charge (Rp)", min_value=0.0, value=float(st.session_state.service), step=1000.0)
    st.session_state.discount = c_disc.number_input("Diskon / Promo (Rp)", min_value=0.0, value=float(st.session_state.discount), step=1000.0)
    split_mode = c_mode.radio(
        "Pembagian Pajak/Service/Diskon",
        options=["Proporsional (sesuai pesanan)", "Bagi Rata (semua peserta)"],
        index=0,
    )

# ------------------------------------------
# TAB 2: PERHITUNGAN & RINGKASAN WHATSAPP
# ------------------------------------------
with tab_summary:
    total_items_all = sum(item["qty"] * item["unit_price"] for item in st.session_state.items)
    grand_total_bill = total_items_all + st.session_state.tax + st.session_state.service - st.session_state.discount

    unassigned_items = [item for item in st.session_state.items if not item["assigned_to"]]
    if unassigned_items:
        st.warning(
            f"Ada **{len(unassigned_items)} item** yang belum ditugaskan ke peserta manapun "
            f"({', '.join(i['name'] for i in unassigned_items)}). Pilih pesertanya di tab pertama agar total sesuai."
        )

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Subtotal Item", format_rp(total_items_all))
    m2.metric("Pajak + Service", format_rp(st.session_state.tax + st.session_state.service))
    m3.metric("Diskon", f"-{format_rp(st.session_state.discount)}")
    m4.metric("Grand Total Struk", format_rp(grand_total_bill))

    st.divider()

    person_details = {p: {"items": [], "subtotal": 0.0} for p in st.session_state.participants}
    for item in st.session_state.items:
        assigned = [p for p in item["assigned_to"] if p in person_details]
        if assigned:
            line_total = item["qty"] * item["unit_price"]
            share = line_total / len(assigned)
            for p in assigned:
                label_qty = f"{item['qty']}x " if item["qty"] > 1 else ""
                shared_note = f" (patungan {len(assigned)} org)" if len(assigned) > 1 else ""
                person_details[p]["items"].append((f"{label_qty}{item['name']}{shared_note}", share))
                person_details[p]["subtotal"] += share

    total_assigned_sub = sum(d["subtotal"] for d in person_details.values())

    wa_lines = [
        f"🧾 *TAGIHAN PATUNGAN — {st.session_state.store_name}*",
        f"Total Struk: *{format_rp(grand_total_bill)}*",
        "----------------------------------",
    ]

    if not st.session_state.participants:
        st.info("Tambahkan peserta di sidebar terlebih dahulu.")
    else:
        col_cards = st.columns(2)
        for i, person in enumerate(st.session_state.participants):
            data = person_details[person]
            p_sub = data["subtotal"]

            if split_mode.startswith("Proporsional"):
                ratio = (p_sub / total_assigned_sub) if total_assigned_sub > 0 else 0.0
            else:
                denom = len(st.session_state.participants)
                ratio = (1.0 / denom) if denom > 0 else 0.0

            p_tax = st.session_state.tax * ratio
            p_srv = st.session_state.service * ratio
            p_disc = st.session_state.discount * ratio
            p_total = p_sub + p_tax + p_srv - p_disc

            is_paid = st.session_state.paid_status.get(person, False)
            status_badge = "✅ LUNAS" if is_paid else "⏳ BELUM LUNAS"

            with col_cards[i % 2]:
                with st.container(border=True):
                    h1, h2 = st.columns([3, 2])
                    h1.subheader(f"👤 {person}")
                    st.session_state.paid_status[person] = h2.checkbox(
                        "Sudah Bayar",
                        value=is_paid,
                        key=f"paid_{person}",
                    )

                    st.markdown(f"### {format_rp(p_total)}  `{status_badge}`")

                    if data["items"]:
                        for item_label, item_share in data["items"]:
                            st.write(f"• {item_label}: **{format_rp(item_share)}**")
                    else:
                        st.caption("Belum ada item yang dipilih.")

                    if p_tax > 0 or p_srv > 0 or p_disc > 0:
                        st.caption(
                            f"Pajak: {format_rp(p_tax)} | Service: {format_rp(p_srv)} | Diskon: -{format_rp(p_disc)}"
                        )

            wa_lines.append(
                f"👤 *{person}* — *{format_rp(p_total)}* ({'LUNAS ✅' if st.session_state.paid_status[person] else 'Belum Lunas'})"
            )
            for item_label, item_share in data["items"]:
                wa_lines.append(f"   - {item_label}: {format_rp(item_share)}")
            if p_tax + p_srv > 0:
                wa_lines.append(f"   - Pajak & Service: {format_rp(p_tax + p_srv)}")
            if p_disc > 0:
                wa_lines.append(f"   - Diskon: -{format_rp(p_disc)}")
            wa_lines.append("")

    if st.session_state.payment_info.strip():
        wa_lines.append("----------------------------------")
        wa_lines.append("💳 *Transfer ke:*")
        wa_lines.append(st.session_state.payment_info.strip())

    wa_text = "\n".join(wa_lines)
    wa_url = f"https://wa.me/?text={urllib.parse.quote(wa_text)}"

    st.divider()
    st.subheader("📲 Bagikan Ringkasan Tagihan")
    col_wa1, col_wa2 = st.columns([2, 1])
    with col_wa1:
        st.text_area("Teks Siap Salin", value=wa_text, height=220)
    with col_wa2:
        st.write("")
        st.write("")
        st.link_button("💬 Kirim ke WhatsApp", wa_url, type="primary", use_container_width=True)
        st.caption("Klik tombol di atas untuk membuka WhatsApp dengan teks tagihan yang sudah terisi otomatis.")
