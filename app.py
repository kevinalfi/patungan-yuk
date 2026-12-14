import json
import urllib.parse
import uuid
from typing import List

import streamlit as st
from google import genai
from google.genai import types
from PIL import Image
from pydantic import BaseModel, Field

# ==========================================
# KONFIGURASI HALAMAN
# ==========================================
st.set_page_config(
    page_title="PatunganYuk - Split Bill & OCR Struk",
    page_icon="🧾",
    layout="wide",
)

# ==========================================
# SKEMA OUTPUT OCR (PYDANTIC)
# ==========================================
class ReceiptItem(BaseModel):
    name: str = Field(description="Nama menu atau barang pada struk")
    qty: int = Field(description="Jumlah unit barang (minimal 1)")
    unit_price: float = Field(description="Harga satuan barang dalam angka (tanpa simbol mata uang)")


class ReceiptData(BaseModel):
    store_name: str = Field(description="Nama restoran, kafe, atau toko")
    items: List[ReceiptItem] = Field(description="Daftar item yang dibeli")
    tax: float = Field(description="Total pajak / PB1 / PPN dalam rupiah (0 jika tidak ada)")
    service_charge: float = Field(description="Total service charge dalam rupiah (0 jika tidak ada)")
    discount: float = Field(description="Total diskon/potongan dalam angka positif (0 jika tidak ada)")


# ==========================================
# FUNGSI BANTUAN
# ==========================================
def format_rp(amount: float) -> str:
    return f"Rp {int(round(amount)):,}".replace(",", ".")


def get_api_key() -> str:
    """Ambil API key dari Streamlit Secrets (untuk cloud) atau input sidebar (untuk lokal)."""
    try:
        if "GEMINI_API_KEY" in st.secrets:
            return st.secrets["GEMINI_API_KEY"]
    except Exception:
        pass
    return st.session_state.get("manual_api_key", "")


def scan_receipt_with_gemini(image: Image.Image, api_key: str) -> ReceiptData:
    client = genai.Client(api_key=api_key)
    prompt = (
        "Ekstrak informasi dari foto struk belanja/restoran ini dengan teliti. "
        "Pastikan `unit_price` adalah HARGA SATUAN per item (jika di struk hanya tertulis total harga untuk qty > 1, "
        "bagi total harga tersebut dengan qty). "
        "Semua nilai mata uang harus berupa angka murni dalam Rupiah tanpa titik/koma pemisah ribuan. "
        "Jika pajak, service charge, atau diskon tidak tertera, isi dengan 0."
    )
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=[prompt, image],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ReceiptData,
            temperature=0.1,
        ),
    )
    return ReceiptData.model_validate_json(response.text)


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


# ==========================================
# SIDEBAR: API KEY, SCAN STRUK & PESERTA
# ==========================================
with st.sidebar:
    st.title("🧾 PatunganYuk")
    st.caption("Split Bill & OCR Struk Otomatis")

    # API Key check
    api_key = get_api_key()
    if not api_key:
        st.warning("API Key Gemini belum diatur di Secrets.")
        st.session_state.manual_api_key = st.text_input(
            "Masukkan Gemini API Key",
            type="password",
            help="Dapatkan gratis di aistudio.google.com",
        )
        api_key = st.session_state.manual_api_key

    st.divider()

    # Upload Struk / Demo
    st.subheader("1. Pindai Struk (OCR)")
    uploaded_file = st.file_uploader("Upload foto struk (JPG/PNG)", type=["jpg", "jpeg", "png"])

    if uploaded_file is not None:
        img = Image.open(uploaded_file)
        st.image(img, caption="Pratinjau Struk", use_container_width=True)
        if st.button("🔍 Scan Struk dengan AI", type="primary", use_container_width=True):
            if not api_key:
                st.error("Masukkan Gemini API Key terlebih dahulu.")
            else:
                with st.spinner("Membaca struk dengan Gemini AI..."):
                    try:
                        result = scan_receipt_with_gemini(img, api_key)
                        st.session_state.store_name = result.store_name or "Struk Belanja"
                        st.session_state.items = [
                            {
                                "id": str(uuid.uuid4()),
                                "name": item.name,
                                "qty": max(1, int(item.qty)),
                                "unit_price": float(item.unit_price),
                                "assigned_to": [],
                            }
                            for item in result.items
                        ]
                        st.session_state.tax = float(result.tax)
                        st.session_state.service = float(result.service_charge)
                        st.session_state.discount = float(result.discount)
                        st.success(f"Berhasil memindai {len(result.items)} item!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Gagal memindai struk: {e}")

    if st.button("✨ Gunakan Struk Contoh (Demo)", use_container_width=True):
        load_demo_data()
        st.rerun()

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

    # Tampilkan dan hapus peserta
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
    # Form tambah item manual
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

                # Validasi default agar selalu ada dalam daftar peserta aktif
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

    # Pajak, Service, Diskon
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
    # Hitung subtotal
    total_items_all = sum(item["qty"] * item["unit_price"] for item in st.session_state.items)
    grand_total_bill = total_items_all + st.session_state.tax + st.session_state.service - st.session_state.discount

    unassigned_items = [item for item in st.session_state.items if not item["assigned_to"]]
    if unassigned_items:
        st.warning(
            f"Ada **{len(unassigned_items)} item** yang belum ditugaskan ke peserta manapun "
            f"({', '.join(i['name'] for i in unassigned_items)}). Pilih pesertanya di tab pertama agar total sesuai."
        )

    # Metrik Ringkas
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Subtotal Item", format_rp(total_items_all))
    m2.metric("Pajak + Service", format_rp(st.session_state.tax + st.session_state.service))
    m3.metric("Diskon", f"-{format_rp(st.session_state.discount)}")
    m4.metric("Grand Total Struk", format_rp(grand_total_bill))

    st.divider()

    # Hitung bagian masing-masing peserta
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
    active_participants = [p for p, d in person_details.items() if d["subtotal"] > 0]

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

            # Tambahkan ke teks WhatsApp
            wa_lines.append(f"👤 *{person}* — *{format_rp(p_total)}* ({'LUNAS ✅' if st.session_state.paid_status[person] else 'Belum Lunas'})")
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
