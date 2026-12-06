"""HTML pages. Each page is a Jinja template; its script calls the JSON API and the contracts."""

from flask import Blueprint, abort, render_template
from sqlalchemy import select

from .extensions import db
from .models import Invoice

bp = Blueprint("views", __name__)

PAGES = {
    "/": ("index.html", "Home"),
    "/onboard": ("onboard.html", "Company onboarding"),
    "/supplier": ("supplier.html", "Supplier"),
    "/buyer": ("buyer.html", "Buyer"),
    "/financier": ("financier.html", "Financier"),
    "/admin": ("admin.html", "Verifier"),
}


def _page(template: str, title: str):
    def view():
        return render_template(template, title=title)

    return view


for path, (template, title) in PAGES.items():
    bp.add_url_rule(path, endpoint=template.removesuffix(".html"), view_func=_page(template, title))


@bp.get("/invoices/<row_id:invoice_id>")
def invoice_page(invoice_id: int):
    """A draft, by its database id. Registered invoices use the token URL below."""
    return render_template("invoice.html", title="Invoice", invoice_id=invoice_id)


@bp.get("/invoices/token/<token_id:token_id>")
def invoice_token_page(token_id: int):
    """A registered invoice, by its on-chain token id, so the URL matches the number users see."""
    invoice_id = db.session.execute(select(Invoice.id).filter_by(token_id=token_id)).scalar()
    if invoice_id is None:
        abort(404)
    return render_template("invoice.html", title=f"Invoice #{token_id}", invoice_id=invoice_id)
