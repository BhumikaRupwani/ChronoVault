// SPDX-License-Identifier: MIT
pragma solidity ^0.8.30;

/// @notice Immutable ciphertext commitments and unlock times.
/// @dev This contract never contains secrets or decrypts files. A trusted
/// off-chain vault holds the key and enforces account authorization.
contract ChronoVault {
    struct Capsule {
        bytes32 commitment;
        uint64 unlockAt;
        address registrar;
    }

    mapping(bytes32 => Capsule) private capsules;
    event Sealed(bytes32 indexed capsuleId, bytes32 commitment, uint64 unlockAt, address indexed registrar);
    error AlreadySealed();
    error InvalidCapsule();
    error UnknownCapsule();

    function seal(bytes32 id, bytes32 commitment, uint64 unlockAt) external {
        if (id == bytes32(0) || commitment == bytes32(0) || unlockAt <= block.timestamp) revert InvalidCapsule();
        if (capsules[id].registrar != address(0)) revert AlreadySealed();
        capsules[id] = Capsule(commitment, unlockAt, msg.sender);
        emit Sealed(id, commitment, unlockAt, msg.sender);
    }

    function getCapsule(bytes32 id) external view returns (bytes32 commitment, uint64 unlockAt, address registrar) {
        Capsule storage capsule = capsules[id];
        if (capsule.registrar == address(0)) revert UnknownCapsule();
        return (capsule.commitment, capsule.unlockAt, capsule.registrar);
    }

    function isUnlocked(bytes32 id) external view returns (bool) {
        Capsule storage capsule = capsules[id];
        return capsule.registrar != address(0) && block.timestamp >= capsule.unlockAt;
    }
    // Public testnet records are scoped to their sender. Another wallet cannot
    // occupy an ID by front-running a pending registration.
    function scopedKey(bytes32 id, address registrar) private pure returns (bytes32) {
        return keccak256(abi.encode(id, registrar));
    }

    function sealScoped(bytes32 id, bytes32 commitment, uint64 unlockAt) external {
        if (id == bytes32(0) || commitment == bytes32(0) || unlockAt <= block.timestamp) revert InvalidCapsule();
        bytes32 key = scopedKey(id, msg.sender);
        if (scopedCapsules[key].registrar != address(0)) revert AlreadySealed();
        scopedCapsules[key] = Capsule(commitment, unlockAt, msg.sender);
        emit Sealed(id, commitment, unlockAt, msg.sender);
    }

    mapping(bytes32 => Capsule) private scopedCapsules;

    function getScopedCapsule(bytes32 id, address registrar) external view returns (bytes32 commitment, uint64 unlockAt, address registeredBy) {
        Capsule storage capsule = scopedCapsules[scopedKey(id, registrar)];
        if (capsule.registrar == address(0)) revert UnknownCapsule();
        return (capsule.commitment, capsule.unlockAt, capsule.registrar);
    }

    function isScopedUnlocked(bytes32 id, address registrar) external view returns (bool) {
        Capsule storage capsule = scopedCapsules[scopedKey(id, registrar)];
        return capsule.registrar != address(0) && block.timestamp >= capsule.unlockAt;
    }
}
