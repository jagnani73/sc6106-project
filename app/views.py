"""HTML pages. Each page is a Jinja template; its script calls the JSON API and the contracts."""

from flask import Blueprint, render_template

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


@bp.get("/invoices/<int:invoice_id>")
def invoice_page(invoice_id: int):
    return render_template("invoice.html", title=f"Invoice {invoice_id}", invoice_id=invoice_id)
