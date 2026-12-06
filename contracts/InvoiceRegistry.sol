// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ERC721} from "@openzeppelin/contracts@5.6.1/token/ERC721/ERC721.sol";
import {AccessControl} from "@openzeppelin/contracts@5.6.1/access/AccessControl.sol";

/// @title InvoiceRegistry
/// @notice Registers verified companies and records each invoice as an ERC-721 token.
/// @dev Blocks double financing. One invoice key (supplier UEN, buyer UEN, invoice number) and one document
///      key (supplier UEN, document hash) can back only one live invoice. A key is released only when the buyer
///      rejects the invoice or the supplier cancels it before funding. The admin sets the market address once;
///      after that, only the market can change financing status or move a token, and nobody can replace it.
contract InvoiceRegistry is ERC721, AccessControl {
    bytes32 public constant VERIFIER_ROLE = keccak256("VERIFIER_ROLE");

    uint64 public constant MAX_TENOR = 365 days;

    enum Status {
        None,
        Pending,
        Confirmed,
        Rejected,
        Cancelled,
        Listed,
        Funded,
        Repaid,
        Defaulted
    }

    struct Company {
        bytes32 uenHash;
        string name;
        bool active;
        bool financier; // may fund invoices, for example a bank or a licensed lender
    }

    struct Invoice {
        address supplier;
        address buyer;
        uint256 faceValue;
        uint64 issuedAt;
        uint64 dueDate;
        Status status;
        bytes32 invoiceKey;
        bytes32 docHash;
    }

    /// @notice The only contract allowed to change financing status and move tokens. Set once.
    address public market;
    uint256 public nextTokenId = 1;

    mapping(address => Company) private _companies;
    mapping(bytes32 => address) public walletOfUen;
    mapping(uint256 => Invoice) private _invoices;
    /// @notice Token id of the live invoice that holds an invoice key, or 0.
    mapping(bytes32 => uint256) public tokenIdOfKey;
    /// @notice Token id of the live invoice that holds a document key, or 0.
    mapping(bytes32 => uint256) public tokenIdOfDocKey;

    string private _baseTokenURI;

    event MarketSet(address indexed market);
    event CompanyRegistered(address indexed wallet, bytes32 indexed uenHash, string name, bool financier);
    event CompanyStatusChanged(address indexed wallet, bool active);
    event CompanyFinancierChanged(address indexed wallet, bool financier);
    event InvoiceCreated(
        uint256 indexed tokenId,
        address indexed supplier,
        address indexed buyer,
        uint256 faceValue,
        uint64 dueDate,
        bytes32 invoiceKey,
        bytes32 docHash
    );
    event InvoiceStatusChanged(uint256 indexed tokenId, Status from, Status to);

    error InvalidInput();
    error AlreadyRegistered();
    error MarketAlreadySet();
    error NotMarket();
    error NotActiveCompany(address account);
    error DuplicateInvoice(uint256 existingTokenId);
    error DuplicateDocument(uint256 existingTokenId);
    error InvoiceNotFound(uint256 tokenId);
    error NotBuyer();
    error NotSupplier();
    error InvalidStatus(Status current);
    error TransfersRestricted();

    modifier onlyMarket() {
        if (msg.sender != market) revert NotMarket();
        _;
    }

    constructor() ERC721("SC6106 Invoice", "INV") {
        _grantRole(DEFAULT_ADMIN_ROLE, msg.sender);
        _grantRole(VERIFIER_ROLE, msg.sender);
    }

    /// @notice Links the market contract. Callable once, so the admin can never take over financing later.
    function setMarket(address market_) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (market != address(0)) revert MarketAlreadySet();
        if (market_ == address(0)) revert InvalidInput();
        market = market_;
        emit MarketSet(market_);
    }

    // ---------------------------------------------------------------- companies

    /// @notice Links a wallet to a verified company. One wallet per UEN, one UEN per wallet.
    /// @param financier True if the company may fund invoices.
    function registerCompany(address wallet, bytes32 uenHash, string calldata name, bool financier)
        external
        onlyRole(VERIFIER_ROLE)
    {
        if (wallet == address(0) || uenHash == bytes32(0) || bytes(name).length == 0) revert InvalidInput();
        if (_companies[wallet].uenHash != bytes32(0) || walletOfUen[uenHash] != address(0)) {
            revert AlreadyRegistered();
        }
        _companies[wallet] = Company({uenHash: uenHash, name: name, active: true, financier: financier});
        walletOfUen[uenHash] = wallet;
        emit CompanyRegistered(wallet, uenHash, name, financier);
    }

    /// @notice Suspends or restores a registered company.
    function setCompanyActive(address wallet, bool active) external onlyRole(VERIFIER_ROLE) {
        if (_companies[wallet].uenHash == bytes32(0)) revert NotActiveCompany(wallet);
        _companies[wallet].active = active;
        emit CompanyStatusChanged(wallet, active);
    }

    /// @notice Grants or removes a registered company's right to fund invoices.
    function setFinancier(address wallet, bool financier) external onlyRole(VERIFIER_ROLE) {
        if (_companies[wallet].uenHash == bytes32(0)) revert NotActiveCompany(wallet);
        _companies[wallet].financier = financier;
        emit CompanyFinancierChanged(wallet, financier);
    }

    function getCompany(address wallet) external view returns (Company memory) {
        return _companies[wallet];
    }

    function isActiveCompany(address wallet) public view returns (bool) {
        return _companies[wallet].active;
    }

    /// @notice True for an active company that may fund invoices.
    function isFinancier(address wallet) external view returns (bool) {
        Company storage company = _companies[wallet];
        return company.active && company.financier;
    }

    // ---------------------------------------------------------------- invoices

    /// @notice The duplicate-detection key of an invoice.
    function invoiceKeyOf(bytes32 supplierUenHash, bytes32 buyerUenHash, bytes32 invoiceNumberHash)
        public
        pure
        returns (bytes32)
    {
        return keccak256(abi.encode(supplierUenHash, buyerUenHash, invoiceNumberHash));
    }

    /// @notice The duplicate-detection key of a document. Scoped to the supplier, so another company cannot
    ///         block a supplier's document by registering the same hash first.
    function docKeyOf(bytes32 supplierUenHash, bytes32 docHash) public pure returns (bytes32) {
        return keccak256(abi.encode(supplierUenHash, docHash));
    }

    /// @notice Records a new invoice and mints its token to the supplier (the caller).
    /// @param invoiceNumberHash keccak256 of the normalised invoice number. The number stays off-chain.
    /// @param docHash keccak256 of the invoice document.
    function createInvoice(
        address buyer,
        bytes32 invoiceNumberHash,
        uint256 faceValue,
        uint64 dueDate,
        bytes32 docHash
    ) external returns (uint256 tokenId) {
        Company storage supplierCo = _companies[msg.sender];
        Company storage buyerCo = _companies[buyer];
        if (!supplierCo.active) revert NotActiveCompany(msg.sender);
        if (!buyerCo.active) revert NotActiveCompany(buyer);
        if (
            buyer == msg.sender || faceValue == 0 || invoiceNumberHash == bytes32(0) || docHash == bytes32(0)
                || dueDate <= block.timestamp || dueDate > block.timestamp + MAX_TENOR
        ) revert InvalidInput();

        bytes32 key = invoiceKeyOf(supplierCo.uenHash, buyerCo.uenHash, invoiceNumberHash);
        bytes32 docKey = docKeyOf(supplierCo.uenHash, docHash);
        if (tokenIdOfKey[key] != 0) revert DuplicateInvoice(tokenIdOfKey[key]);
        if (tokenIdOfDocKey[docKey] != 0) revert DuplicateDocument(tokenIdOfDocKey[docKey]);

        tokenId = nextTokenId++;
        _invoices[tokenId] = Invoice({
            supplier: msg.sender,
            buyer: buyer,
            faceValue: faceValue,
            issuedAt: uint64(block.timestamp),
            dueDate: dueDate,
            status: Status.Pending,
            invoiceKey: key,
            docHash: docHash
        });
        tokenIdOfKey[key] = tokenId;
        tokenIdOfDocKey[docKey] = tokenId;
        _mint(msg.sender, tokenId);

        emit InvoiceCreated(tokenId, msg.sender, buyer, faceValue, dueDate, key, docHash);
        emit InvoiceStatusChanged(tokenId, Status.None, Status.Pending);
    }

    /// @notice The buyer accepts the invoice as a valid debt.
    function confirmInvoice(uint256 tokenId) external {
        Invoice storage inv = _existing(tokenId);
        if (msg.sender != inv.buyer) revert NotBuyer();
        _move(tokenId, inv, Status.Pending, Status.Confirmed);
    }

    /// @notice The buyer disputes the invoice. Its keys become free again.
    function rejectInvoice(uint256 tokenId) external {
        Invoice storage inv = _existing(tokenId);
        if (msg.sender != inv.buyer) revert NotBuyer();
        _move(tokenId, inv, Status.Pending, Status.Rejected);
        _release(inv);
    }

    /// @notice The supplier withdraws an invoice before it is listed. Its keys become free again.
    function cancelInvoice(uint256 tokenId) external {
        Invoice storage inv = _existing(tokenId);
        if (msg.sender != inv.supplier) revert NotSupplier();
        if (inv.status != Status.Pending && inv.status != Status.Confirmed) revert InvalidStatus(inv.status);
        _move(tokenId, inv, inv.status, Status.Cancelled);
        _release(inv);
    }

    function getInvoice(uint256 tokenId) external view returns (Invoice memory) {
        return _existing(tokenId);
    }

    function statusOf(uint256 tokenId) external view returns (Status) {
        return _invoices[tokenId].status;
    }

    // ---------------------------------------------------------------- market hooks

    function markListed(uint256 tokenId) external onlyMarket {
        _move(tokenId, _existing(tokenId), Status.Confirmed, Status.Listed);
    }

    function markDelisted(uint256 tokenId) external onlyMarket {
        _move(tokenId, _existing(tokenId), Status.Listed, Status.Confirmed);
    }

    /// @notice Moves the token from the supplier to the financier, who then receives the repayment.
    function markFunded(uint256 tokenId, address financier) external onlyMarket {
        Invoice storage inv = _existing(tokenId);
        _move(tokenId, inv, Status.Listed, Status.Funded);
        _transfer(inv.supplier, financier, tokenId);
    }

    function markRepaid(uint256 tokenId) external onlyMarket {
        Invoice storage inv = _existing(tokenId);
        if (inv.status != Status.Funded && inv.status != Status.Defaulted) revert InvalidStatus(inv.status);
        _move(tokenId, inv, inv.status, Status.Repaid);
    }

    function markDefaulted(uint256 tokenId) external onlyMarket {
        _move(tokenId, _existing(tokenId), Status.Funded, Status.Defaulted);
    }

    // ---------------------------------------------------------------- admin

    function setBaseURI(string calldata baseURI) external onlyRole(DEFAULT_ADMIN_ROLE) {
        _baseTokenURI = baseURI;
    }

    // ---------------------------------------------------------------- internals

    function _existing(uint256 tokenId) private view returns (Invoice storage inv) {
        inv = _invoices[tokenId];
        if (inv.status == Status.None) revert InvoiceNotFound(tokenId);
    }

    function _move(uint256 tokenId, Invoice storage inv, Status expected, Status next) private {
        if (inv.status != expected) revert InvalidStatus(inv.status);
        inv.status = next;
        emit InvoiceStatusChanged(tokenId, expected, next);
    }

    function _release(Invoice storage inv) private {
        delete tokenIdOfKey[inv.invoiceKey];
        delete tokenIdOfDocKey[docKeyOf(_companies[inv.supplier].uenHash, inv.docHash)];
    }

    function _baseURI() internal view override returns (string memory) {
        return _baseTokenURI;
    }

    /// @dev Mints pass. Every later transfer must come from the market.
    function _update(address to, uint256 tokenId, address auth) internal override returns (address) {
        if (_ownerOf(tokenId) != address(0) && msg.sender != market) revert TransfersRestricted();
        return super._update(to, tokenId, auth);
    }

    function supportsInterface(bytes4 interfaceId) public view override(ERC721, AccessControl) returns (bool) {
        return super.supportsInterface(interfaceId);
    }
}
