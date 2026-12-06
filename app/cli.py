import click

from .chain import get_chain
from .indexer import sync


def register_cli(app) -> None:
    @app.cli.command("sync-chain")
    @click.option("--chunks", default=200, help="Most block ranges to scan in this run.")
    def sync_chain(chunks: int):
        """Index registry and market events from the chain into the database."""
        chain = get_chain()
        if not chain.configured:
            raise click.ClickException(f"No deployment file at {app.config['DEPLOYMENT_FILE']}.")
        result = sync(chain, app.config["SYNC_CHUNK_BLOCKS"], chunks, app.config["SYNC_CONFIRMATIONS"],
                      app.config["SYNC_OVERLAP_BLOCKS"])
        click.echo(result)
