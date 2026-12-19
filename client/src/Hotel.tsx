export function Hotel() {
  return (
    <svg aria-hidden="true" viewBox="0 0 520 360" className="w-full">
      <defs>
        <linearGradient id="sky" x2="0" y2="1">
          <stop stopColor="#edbd80" />
          <stop offset="1" stopColor="#fff1c7" />
        </linearGradient>
        <pattern
          id="windows"
          width="32"
          height="41"
          patternUnits="userSpaceOnUse"
        >
          <path fill="#0b4143" d="M5 3h20v32H5z" />
          <path fill="#f5cd8e" d="M7 5h7v21H7zm9 0h7v21h-7z" />
          <path stroke="#88b7a2" d="M3 29h24M3 33h24" />
        </pattern>
        <g id="tree">
          <path fill="#082e33" d="M0 0Q-36 0 0-148Q36 0 0 0" />
          <path
            stroke="#427772"
            fill="none"
            d="M0 10v-124M0-42l-9-15m9 32 11-20M0-65l6-12"
          />
        </g>
      </defs>
      <circle cx="328" cy="148" r="122" fill="url(#sky)" />
      <path fill="#437e75" d="M0 202Q90 119 211 202T520 156V360H0" />
      <path fill="#245858" d="M0 203Q80 250 260 198T520 211V360H0" />
      <path
        stroke="#ecdcaf"
        fill="none"
        d="M66 113h130m-91-9h54m238 10h105m-87-9h42"
      />
      <path
        fill="#37706a"
        stroke="#e7c28b"
        strokeWidth="3"
        d="M68 326V181h69v-48h69V88h108v45h69v48h69v145z"
      />
      <path
        fill="url(#windows)"
        d="M71 327V204h64v123zm66 0V163h63v164zm72-99V122h104v106zm111 99V163h63v164zm65 0V204h64v123z"
      />
      <path
        fill="#123f42"
        stroke="#e9c489"
        strokeWidth="3"
        d="M186 320v-94h148v94M196 91h128v28H196z"
      />
      <text
        x="260"
        y="111"
        textAnchor="middle"
        fill="#ffda9c"
        fontSize="15"
        letterSpacing="6"
      >
        HOTEL
      </text>
      <path fill="#ecc48a" d="M220 319v-36a40 40 0 0 1 80 0v36" />
      <path
        stroke="#174749"
        strokeWidth="4"
        fill="none"
        d="M260 243v76m-23-68v68m46-68v68m-63-36h80"
      />
      <path
        stroke="#f1d09a"
        strokeWidth="4"
        d="M179 226h162M196 319h128m-140 8h152M225 85V72h70v13m-35-13V43"
      />
      <path fill="#f4bb79" d="M260 43l31 9-31 8" />
      <use href="#tree" x="64" y="322" />
      <use href="#tree" x="99" y="344" />
      <use href="#tree" x="449" y="328" />
      <use href="#tree" x="480" y="301" />
      <path
        fill="#082e33"
        d="M0 278q73-20 121 29 45-26 92 25h94q50-47 90-27 65-50 123-22v77H0"
      />
      <path fill="#86a798" d="M215 333h90l73 27H142z" />
    </svg>
  );
}
