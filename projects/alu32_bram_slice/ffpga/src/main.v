`timescale 1ns/1ps
// V5 experimental: one BRAM slice; each of 32 addresses stores
// bit i of {HI, LO, B, A} in data bits [3:0]. No wide fabric registers.
// BRAM0 is EXTERNAL to the RTL fabric. Connect in I/O Planner.
(* top *) module main(
    (* iopad_external_pin, clkbuf_inhibit *) input wire CLK,
    (* iopad_external_pin *) output wire CLK_en,
    (* iopad_external_pin *) output wire pll_en, pll_bypass, pll_clk_selection,
    (* iopad_external_pin *) output wire [5:0] pll_refdiv,
    (* iopad_external_pin *) output wire [11:0] pll_fbdiv,
    (* iopad_external_pin *) output wire [2:0] pll_postdiv1, pll_postdiv2,
    (* iopad_external_pin *) input wire RESET, SPI_SCLK, SPI_CS_N, SPI_MOSI,
    (* iopad_external_pin *) output wire SPI_MISO, SPI_MISO_en,
    (* iopad_external_pin *) output wire [1:0] BRAM0_RATIO,
    (* iopad_external_pin *) output wire [8:0] BRAM0_READ_ADDR, BRAM0_WRITE_ADDR,
    (* iopad_external_pin *) output wire [7:0] BRAM0_DATA_IN,
    (* iopad_external_pin *) input wire [7:0] BRAM0_DATA_OUT,
    (* iopad_external_pin *) output wire BRAM0_WEN, BRAM0_REN, BRAM0_WCLKEN, BRAM0_RCLKEN
);
    assign CLK_en=1'b1;
    assign pll_en=1'b1;
    assign pll_bypass=1'b0;
    assign pll_clk_selection=1'b0;
    assign pll_refdiv=6'd1;
    assign pll_fbdiv=12'd21;
    assign pll_postdiv1=3'd7;
    assign pll_postdiv2=3'd6;
    assign BRAM0_RATIO=2'b00; // 512 x 8
    assign BRAM0_WCLKEN=1'b0;
    assign BRAM0_RCLKEN=1'b0;

    reg [1:0] rst;
    always @(posedge CLK) rst <= {rst[0], RESET};
    wire reset=rst[1];
    reg [2:0] sclk, cs;
    reg [1:0] mosi;
    wire rise=sclk[1] & ~sclk[2];
    wire fall=~sclk[1] & sclk[2];
    wire csrise=cs[1] & ~cs[2];
    wire m=mosi[1];
    always @(posedge CLK) begin
        if(reset) begin sclk<=0; cs<=7; mosi<=0; end
        else begin sclk<={sclk[1:0],SPI_SCLK}; cs<={cs[1:0],SPI_CS_N}; mosi<={mosi[0],SPI_MOSI}; end
    end

    localparam [3:0] RX=0, BASIC=1, MUL_PRE=2, MUL_ADD=3, MUL_LINK=4,
                     MUL_SHIFT=5, DIV_PRE=6, DIV_SUB=7, DIV_RESTORE=8,
                     DIV_Q=9, DIV_ZERO=10, FLAGS=11, TX=12;
    reg [3:0] state, cmd;
    reg [6:0] count;
    reg [4:0] idx, iteration;
    reg [1:0] phase;
    reg carry, link_lo, link_hi, quotient, b_nonzero;
    reg flag_c, flag_z, flag_n, flag_v, flag_d;
    wire mul=(cmd==4'hA), div=(cmd==4'h9);
    wire compute=(state!=RX && state!=TX);
    wire execute=(phase==3);
    reg [3:0] read_latch;
    always @(posedge CLK) if (!BRAM0_REN) read_latch <= BRAM0_DATA_OUT[3:0];
    wire a=read_latch[0], b=read_latch[1];
    wire lo=read_latch[2], hi=read_latch[3];
    // One full adder. Division left shift is folded into subtraction.
    wire x=(state==DIV_SUB)?link_hi:((state==BASIC)?a:hi);
    wire y=(state==MUL_ADD)?a:b;
    wire subtract=(state==DIV_SUB || (state==BASIC && cmd==4'h1));
    wire ym=y^subtract;
    wire sum=x^ym^carry;
    wire co=(x&ym)|((x^ym)&carry);
    reg basic_bit;
    always @* begin
        case(cmd)
            4'h2: basic_bit=a&b;
            4'h3: basic_bit=a|b;
            4'h4: basic_bit=a^b;
            4'h5: basic_bit=~a;
            4'h6,4'h7: basic_bit=link_lo;
            default: basic_bit=sum;
        endcase
    end
    // SPI bit indices: count 8..39 -> A[31:0], 40..71 -> B[31:0].
    // TX uses the identical count mapping for result and auxiliary.
    wire [4:0] serial_idx=5'd7-count[4:0];
    wire [4:0] addr=compute?idx:serial_idx;
    assign BRAM0_READ_ADDR={4'b0,addr};
    assign BRAM0_WRITE_ADDR={4'b0,addr};
    reg write_now;
    reg [3:0] wd;
    always @* begin
        write_now=0;
        wd={hi,lo,b,a};
        if(!reset) begin
            if(state==RX && !cs[1] && rise && count>=8 && count<72) begin
                write_now=1;
                if(count<40) wd={3'b000,m}; // initializes all lanes
                else wd={1'b0,(mul?m:(div?a:1'b0)),m,a};
            end else if(compute && execute) begin
                case(state)
                    BASIC: begin write_now=1; wd={1'b0,basic_bit,b,a}; end
                    MUL_ADD: begin write_now=1; wd={sum,lo,b,a}; end
                    MUL_SHIFT: begin write_now=1; wd={link_hi,link_lo,b,a}; end
                    DIV_SUB: begin write_now=1; wd={sum,link_lo,b,a}; end
                    DIV_RESTORE: begin write_now=1; wd={sum,lo,b,a}; end
                    DIV_Q: begin write_now=1; wd={hi,quotient,b,a}; end
                    DIV_ZERO: begin write_now=1; wd={a,1'b1,b,a}; end
                    default: begin end
                endcase
            end
        end
    end
    assign BRAM0_DATA_IN={4'b0,wd};
    assign BRAM0_WEN=~write_now;
    // Avoid same-address read/write collision. Address is settled before EXEC.
    assign BRAM0_REN=write_now|reset;
    wire [7:0] status={3'b000,flag_c,flag_z,flag_n,flag_v,flag_d};
    assign SPI_MISO_en=(!reset && !SPI_CS_N && state==TX);
    assign SPI_MISO=(count<8)?status[3'd7-count[2:0]]:
                    (count<40)?lo:((count<72 && (mul||div))?hi:1'b0);

    always @(posedge CLK) begin
        if(reset) begin
            state<=RX; cmd<=0; count<=0; idx<=0; iteration<=0; phase<=0;
            carry<=0; link_lo<=0; link_hi<=0; quotient<=0; b_nonzero<=0;
            flag_c<=0; flag_z<=0; flag_n<=0; flag_v<=0; flag_d<=0;
        end else if(state==RX) begin
            phase<=0;
            if(csrise) begin
                count<=0;
                if(count==72) begin
                    idx<=0; iteration<=0; carry<=0; link_lo<=0; link_hi<=0;
                    flag_c<=0; flag_z<=1; flag_n<=0; flag_v<=0; flag_d<=0;
                    if(mul) state<=MUL_PRE;
                    else if(div && !b_nonzero) begin state<=DIV_ZERO; flag_d<=1; end
                    else if(div) begin state<=DIV_PRE; idx<=31; end
                    else begin
                        state<=BASIC; carry<=(cmd==4'h1 || cmd==4'h8);
                        if(cmd==4'h7) idx<=31;
                    end
                end else b_nonzero<=0;
            end else if(!cs[1] && rise) begin
                if(count<8) begin cmd<={cmd[2:0],m}; b_nonzero<=0; end
                if(count>=40 && count<72) b_nonzero<=b_nonzero|m;
                if(count<73) count<=count+1'b1;
            end
        end else if(state==TX) begin
            if(csrise) begin state<=RX; count<=0; b_nonzero<=0; end
            else if(!cs[1] && fall && count<72) count<=count+1'b1;
        end else if(!execute) begin
            // Three read clocks (including data capture), then consume/write.
            phase<=phase+1'b1;
        end else begin
            phase<=0;
            case(state)
                BASIC: begin
                    carry<=co; link_lo<=a;
                    if((cmd==4'h7 && idx==0) || (cmd!=4'h7 && idx==31)) begin
                        if(cmd==4'h0 || cmd==4'h8 || cmd==4'h1) begin
                            flag_c<=(cmd==4'h1)?~co:co;
                            flag_v<=carry^co;
                        end else if(cmd==4'h6 || cmd==4'h7) flag_c<=a;
                        state<=FLAGS; idx<=0;
                    end else idx<=(cmd==4'h7)?idx-1'b1:idx+1'b1;
                end
                MUL_PRE: begin // read LO bit 0, conditionally add multiplicand
                    carry<=0;
                    if(lo) state<=MUL_ADD;
                    else state<=MUL_LINK;
                end
                MUL_ADD: begin
                    carry<=co;
                    if(idx==31) begin idx<=0; state<=MUL_LINK; end
                    else idx<=idx+1'b1;
                end
                MUL_LINK: begin // save HI bit 0 before shifting HI and LO
                    link_lo<=hi; link_hi<=carry; idx<=31; state<=MUL_SHIFT;
                end
                MUL_SHIFT: begin
                    link_lo<=lo; link_hi<=hi;
                    if(idx==0) begin
                        if(iteration==31) state<=FLAGS;
                        else begin iteration<=iteration+1'b1; state<=MUL_PRE; end
                    end else idx<=idx-1'b1;
                end
                DIV_PRE: begin // capture dividend's next MSB
                    link_hi<=lo; link_lo<=0; carry<=1; idx<=0; state<=DIV_SUB;
                end
                DIV_SUB: begin
                    carry<=co; link_hi<=hi; link_lo<=lo;
                    if(idx==31) begin
                        quotient<=hi|co; // high extension bit OR no borrow
                        idx<=0;
                        if(hi|co) state<=DIV_Q;
                        else begin carry<=0; state<=DIV_RESTORE; end
                    end else idx<=idx+1'b1;
                end
                DIV_RESTORE: begin
                    carry<=co;
                    if(idx==31) begin idx<=0; state<=DIV_Q; end
                    else idx<=idx+1'b1;
                end
                DIV_Q: begin
                    if(iteration==31) begin idx<=0; state<=FLAGS; end
                    else begin iteration<=iteration+1'b1; idx<=31; state<=DIV_PRE; end
                end
                DIV_ZERO: begin
                    if(idx==31) begin idx<=0; state<=FLAGS; end
                    else idx<=idx+1'b1;
                end
                FLAGS: begin
                    flag_z<=flag_z & ~lo;
                    if(mul) flag_c<=flag_c | hi;
                    if(idx==31) begin flag_n<=lo; count<=0; state<=TX; end
                    else idx<=idx+1'b1;
                end
                default: state<=RX;
            endcase
        end
    end
endmodule
