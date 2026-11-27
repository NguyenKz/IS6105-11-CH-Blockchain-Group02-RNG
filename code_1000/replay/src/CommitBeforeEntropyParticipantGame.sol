// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

/// @notice Participant-count robustness adapter for commit-before-entropy.
/// @dev Synthetic fixture only; all commitments precede entropy finalization.
contract CommitBeforeEntropyParticipantGame {
    uint256 public constant PRIZE_WEI = 1 ether;
    uint256 public immutable PARTICIPANT_COUNT;
    uint256 public committedCount;
    uint256 public playCount;
    uint256 public targetIndex;
    bool public targetFinalized;
    bytes32 public entropyBlockHash;
    address public winner;
    mapping(address => bytes32) public commitments;
    mapping(address => uint256) public participantIndex;
    mapping(address => bool) public played;
    address[] public participants;
    event Commitment(address indexed participant, uint256 indexed participantIndex, bytes32 commitment);
    event EntropyFinalized(bytes32 indexed entropyBlockHash, uint256 targetIndex);
    event Outcome(address indexed participant, uint256 indexed participantIndex, bytes32 entropy, uint256 targetIndex, bool won);
    constructor(uint256 participantCount_) {
        require(participantCount_ >= 2 && participantCount_ <= 10, "participant count");
        PARTICIPANT_COUNT = participantCount_;
    }
    function commit(bytes32 commitment_) external {
        require(!targetFinalized, "entropy already finalized");
        require(commitment_ != bytes32(0), "missing commitment");
        require(committedCount < PARTICIPANT_COUNT, "commitments complete");
        require(commitments[msg.sender] == bytes32(0), "already committed");
        uint256 index = committedCount;
        commitments[msg.sender] = commitment_;
        participantIndex[msg.sender] = index;
        participants.push(msg.sender);
        committedCount = index + 1;
        emit Commitment(msg.sender, index, commitment_);
    }
    function finalizeEntropy(bytes32 entropyBlockHash_) external {
        require(committedCount == PARTICIPANT_COUNT, "commitments incomplete");
        require(!targetFinalized, "entropy already finalized");
        require(entropyBlockHash_ != bytes32(0), "missing entropy");
        entropyBlockHash = entropyBlockHash_;
        bytes32 digest = entropyBlockHash_;
        for (uint256 i = 0; i < PARTICIPANT_COUNT; i++) digest = keccak256(abi.encode(digest, commitments[participants[i]]));
        targetIndex = uint256(digest) % PARTICIPANT_COUNT;
        targetFinalized = true;
        emit EntropyFinalized(entropyBlockHash_, targetIndex);
    }
    function play(bytes32 secret) external returns (uint256 participantIndex_, bool won) {
        require(targetFinalized, "entropy not finalized");
        require(!played[msg.sender], "already played");
        require(keccak256(abi.encode(secret)) == commitments[msg.sender], "invalid reveal");
        participantIndex_ = participantIndex[msg.sender];
        won = participantIndex_ == targetIndex;
        if (won) winner = msg.sender;
        played[msg.sender] = true;
        playCount += 1;
        emit Outcome(msg.sender, participantIndex_, entropyBlockHash, targetIndex, won);
    }
}
