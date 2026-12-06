// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ERC721} from "@openzeppelin/contracts@5.6.1/token/ERC721/ERC721.sol";
import {AccessControl} from "@openzeppelin/contracts@5.6.1/access/AccessControl.sol";

/// @title InvoiceRegistry
/// @notice Registers verified companies and records each invoice as an ERC-721 token.
/// @dev Blocks double financing. One invoice key (supplier UEN, buyer UEN, invoice number) and one
///      document hash can back only one live invoice. A key is released only when the buyer rejects
///      the invoice or the supplier cancels it before funding. Only the market contract can move a token.
contract InvoiceRegistry is ERC721, AccessControl {
    bytes32 public constant VERIFIER_ROLE = keccak256("VERIFIER_ROLE");
    bytes32 public constant MARKET_ROLE = keccak256("MARKET_ROLE");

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

    uint256 public nextTokenId = 1;

    mapping(address => Company) private _companies;
    mapping(bytes32 => address) public walletOfUen;
    mapping(uint256 => Invoice) private _invoices;
    /// @notice Token id of the live invoice that holds a key, or 0.
    mapping(bytes32 => uint256) public tokenIdOfKey;
    /// @notice Token id of the live invoice that holds a document hash, or 0.
    mapping(bytes32 => uint256) public tokenIdOfDocHash;

    string private _baseTokenURI;

    event CompanyRegistered(address indexed wallet, bytes32 indexed uenHash, string name);
    event CompanyStatusChanged(address indexed wallet, bool active);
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
    error NotActiveCompany(address account);
    error DuplicateInvoice(uint256 existingTokenId);
    error DuplicateDocument(uint256 existingTokenId);
    error InvoiceNotFound(uint256 tokenId);
    error NotBuyer();
    error NotSupplier();
    error InvalidStatus(Status current);
    error TransfersRestricted();

    constructor() ERC721("SC6106 Invoice", "INV") {
        _grantRole(DEFAULT_ADMIN_ROLE, msg.sender);
        _grantRole(VERIFIER_ROLE, msg.sender);
    }

    // ---------------------------------------------------------------- companies

    /// @notice Links a wallet to a verified company. One wallet per UEN, one UEN per wallet.
    function registerCompany(address wallet, bytes32 uenHash, string calldata name)
        external
        onlyRole(VERIFIER_ROLE)
    {
        if (wallet == address(0) || uenHash == bytes32(0) || bytes(name).length == 0) revert InvalidInput();
        if (_companies[wallet].uenHash != bytes32(0) || walletOfUen[uenHash] != address(0)) {
            revert AlreadyRegistered();
        }
        _companies[wallet] = Company({uenHash: uenHash, name: name, active: true});
        walletOfUen[uenHash] = wallet;
        emit CompanyRegistered(wallet, uenHash, name);
    }

    /// @notice Suspends or restores a registered company.
    function setCompanyActive(address wallet, bool active) external onlyRole(VERIFIER_ROLE) {
        if (_companies[wallet].uenHash == bytes32(0)) revert NotActiveCompany(wallet);
        _companies[wallet].active = active;
        emit CompanyStatusChanged(wallet, active);
    }

    function getCompany(address wallet) external view returns (Company memory) {
        return _companies[wallet];
    }

    function isActiveCompany(address wallet) public view returns (bool) {
        return _companies[wallet].active;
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
        if (tokenIdOfKey[key] != 0) revert DuplicateInvoice(tokenIdOfKey[key]);
        if (tokenIdOfDocHash[docHash] != 0) revert DuplicateDocument(tokenIdOfDocHash[docHash]);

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
        tokenIdOfDocHash[docHash] = tokenId;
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

    /// @notice The buyer disputes the invoice. Its key and document hash become free again.
    function rejectInvoice(uint256 tokenId) external {
        Invoice storage inv = _existing(tokenId);
        if (msg.sender != inv.buyer) revert NotBuyer();
        _move(tokenId, inv, Status.Pending, Status.Rejected);
        _release(inv);
    }

    /// @notice The supplier withdraws an invoice before it is listed. Its key and document hash become free.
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

    function markListed(uint256 tokenId) external onlyRole(MARKET_ROLE) {
        _move(tokenId, _existing(tokenId), Status.Confirmed, Status.Listed);
    }

    function markDelisted(uint256 tokenId) external onlyRole(MARKET_ROLE) {
        _move(tokenId, _existing(tokenId), Status.Listed, Status.Confirmed);
    }

    /// @notice Moves the token from the supplier to the financier, who then receives the repayment.
    function markFunded(uint256 tokenId, address financier) external onlyRole(MARKET_ROLE) {
        Invoice storage inv = _existing(tokenId);
        _move(tokenId, inv, Status.Listed, Status.Funded);
        _transfer(inv.supplier, financier, tokenId);
    }

    function markRepaid(uint256 tokenId) external onlyRole(MARKET_ROLE) {
        Invoice storage inv = _existing(tokenId);
        if (inv.status != Status.Funded && inv.status != Status.Defaulted) revert InvalidStatus(inv.status);
        _move(tokenId, inv, inv.status, Status.Repaid);
    }

    function markDefaulted(uint256 tokenId) external onlyRole(MARKET_ROLE) {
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
        delete tokenIdOfDocHash[inv.docHash];
    }

    function _baseURI() internal view override returns (string memory) {
        return _baseTokenURI;
    }

    /// @dev Mints pass. Every later transfer must come from a contract with MARKET_ROLE.
    function _update(address to, uint256 tokenId, address auth) internal override returns (address) {
        if (_ownerOf(tokenId) != address(0) && !hasRole(MARKET_ROLE, msg.sender)) revert TransfersRestricted();
        return super._update(to, tokenId, auth);
    }

    function supportsInterface(bytes4 interfaceId) public view override(ERC721, AccessControl) returns (bool) {
        return super.supportsInterface(interfaceId);
    }
}
