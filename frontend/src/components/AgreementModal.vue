<script setup>
import { ref } from 'vue'
import { acceptAgreement, declineAgreement } from '../store'

const checked = ref(false)
</script>

<template>
  <div class="modal-mask agreement-mask">
    <div class="modal agreement-modal">
      <div class="modal-head">
        <h3>GTO策略学习 免责声明 &amp; 用户使用协议</h3>
      </div>

      <div class="agreement-body">
        <h4>第一条 项目性质</h4>
        <p>
          本项目为免费休闲策略模拟桌游工具，所有游戏内筹码、积分仅为程序内部虚拟标记，<b>不具备任何财产价值，不属于虚拟货币</b>。本系统不提供充值、提现、筹码交易、积分变现、兑换商品、资金结算等任何金融、交易相关功能。
        </p>

        <h4>第二条 禁止行为</h4>
        <p>1. 严禁任何用户利用本平台进行赌博、对赌、线下资金结算、筹码买卖、赌资对账等违反中华人民共和国法律的活动；</p>
        <p>2. 用户不得在游戏聊天、昵称、备注中发布收款、转账、筹码回收、现金对局、赌博邀约等违法信息；</p>
        <p>
          3. 如用户私下约定现金赌博，该行为完全属于用户个人行为，本项目开发者、维护者未参与、未促成、未从中获取任何收益，对此不承担任何法律责任。
        </p>

        <h4>第三条 责任划分</h4>
        <p>1. 开发者仅提供游戏模拟程序，<b>无法监控、控制用户线下私下沟通与资金往来</b>；</p>
        <p>
          2. 若开发者收到举报、发现用户利用本程序从事赌博违法活动，有权立即封禁对应账号、切断访问，并按法律要求向公安机关提交相关线索与访问日志；
        </p>
        <p>3. 因用户自身赌博违法行为产生的一切处罚、民事纠纷、刑事责任，全部由行为人自行承担，和本项目开发者无关。</p>

        <h4>第四条 风险告知</h4>
        <p>
          赌博是《中华人民共和国治安管理处罚法》《中华人民共和国刑法》明确禁止的违法犯罪行为，参与赌博将面临罚款、拘留，情节严重将追究刑事责任。本项目强烈反对任何形式赌博。
        </p>

        <h4>第五条 其他</h4>
        <p>1. 本项目仅用于策略练习、休闲娱乐，不构成任何邀约赌博、博弈的意思表示；</p>
        <p>2. 开发者有权随时修改协议、关停服务、封禁违规账号；</p>
        <p>3. 如您不同意本协议条款，请勿进入、使用本游戏。</p>

        <p class="agreement-tip">如您发现赌博相关违规线索，请直接向公安机关举报。</p>
      </div>

      <label class="agree-check">
        <input type="checkbox" v-model="checked" />
        <span>我已阅读并同意以上全部条款</span>
      </label>

      <div class="modal-actions">
        <button class="btn primary" :disabled="!checked" @click="acceptAgreement">同意并进入</button>
        <button class="btn ghost" @click="declineAgreement">不同意</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.agreement-mask { z-index: 200; }
.agreement-modal {
  display: flex;
  flex-direction: column;
  max-height: 86vh;
  overflow: hidden;
}
.agreement-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding-right: 4px;
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--sub);
  overscroll-behavior: contain;
}
.agreement-body h4 {
  margin: 14px 0 6px;
  font-size: 13px;
  color: var(--ink);
}
.agreement-body h4:first-child { margin-top: 0; }
.agreement-body p { margin: 0 0 6px; }
.agreement-body b { color: var(--ink); }
.agreement-tip { margin-top: 12px; font-weight: 700; color: var(--ink); }
.agree-check {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 12px 0 10px;
  font-size: 13px;
  color: var(--ink);
  cursor: pointer;
  user-select: none;
}
.agree-check input {
  width: 16px;
  height: 16px;
  accent-color: var(--green-2);
  flex: none;
}
</style>
